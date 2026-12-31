//! Linux descriptor-relative access: symlink components are never followed.
use ignore::{Walk, WalkBuilder};
use sha2::{Digest, Sha256};
use std::{
    ffi::CString,
    fs::File,
    io::Read,
    os::fd::{AsRawFd, FromRawFd},
    os::unix::{ffi::OsStrExt, fs::MetadataExt},
    path::{Component, Path, PathBuf},
};

pub type Result<T> = std::result::Result<T, String>;
pub const MAX_FILE: u64 = 4 * 1024 * 1024;
pub fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
fn cstr(s: &std::ffi::OsStr) -> Result<CString> {
    CString::new(s.as_bytes()).map_err(|_| "NUL in path".into())
}
fn open_at(parent: &File, name: &std::ffi::OsStr, flags: i32, mode: u32) -> Result<File> {
    let name = cstr(name)?;
    // SAFETY: parent and name remain valid for openat; a successful fd is owned exactly once.
    let fd = unsafe {
        libc::openat(
            parent.as_raw_fd(),
            name.as_ptr(),
            flags | libc::O_NOFOLLOW | libc::O_CLOEXEC,
            mode as libc::mode_t,
        )
    };
    if fd < 0 {
        Err(std::io::Error::last_os_error().to_string())
    } else {
        Ok(unsafe { File::from_raw_fd(fd) })
    }
}
fn io<T>(r: std::io::Result<T>) -> Result<T> {
    r.map_err(|e| e.to_string())
}
fn open_directory(root: &File, relative: &Path) -> Result<File> {
    // The first openat can borrow the pinned root. Only duplicate it when
    // the caller needs an owned handle to the root itself.
    let mut dir = None;
    for component in relative.components() {
        let Component::Normal(name) = component else {
            return Err("expected a workspace-relative directory".into());
        };
        dir = Some(open_at(
            dir.as_ref().unwrap_or(root),
            name,
            libc::O_RDONLY | libc::O_DIRECTORY,
            0,
        )?);
    }
    match dir {
        Some(dir) => Ok(dir),
        None => io(root.try_clone()),
    }
}
/// Probe a walk entry, never a caller-supplied path. A successful open is
/// sufficient to prune. On any failure use the component-by-component check.
fn can_open_directory(root: &File, relative: &Path) -> bool {
    #[cfg(target_os = "linux")]
    if relative.components().nth(1).is_some() {
        use rustix::fs::{openat2, Mode, OFlags, ResolveFlags};
        // Check all ancestors in the kernel instead of reopening the full
        // chain for every sibling. Older kernels may not support openat2.
        if openat2(
            root,
            relative,
            OFlags::RDONLY | OFlags::DIRECTORY | OFlags::CLOEXEC | OFlags::NOFOLLOW,
            Mode::empty(),
            ResolveFlags::BENEATH | ResolveFlags::NO_SYMLINKS,
        )
        .is_ok()
        {
            return true;
        }
    }
    open_directory(root, relative).is_ok()
}
pub struct Workspace {
    pub root: PathBuf,
    root_fd: File,
}
pub struct Source {
    pub text: String,
    pub hash: String,
    pub mode: u32,
    pub links: u64,
    pub identity: (u64, u64),
}
impl Workspace {
    pub fn new(root: &Path) -> Result<Self> {
        let root = io(root.canonicalize())?;
        let root_fd = io(File::open(&root))?;
        if !io(root_fd.metadata())?.is_dir() {
            return Err("workspace must be a directory".into());
        }
        Ok(Self { root, root_fd })
    }
    pub fn check_root(&self) -> Result<()> {
        let actual = io(std::fs::metadata(&self.root))?;
        let opened = io(self.root_fd.metadata())?;
        if actual.dev() != opened.dev() || actual.ino() != opened.ino() {
            return Err("workspace root was replaced; restart server".into());
        }
        Ok(())
    }
    /// Normalize natural caller paths before any operation, without resolving symlinks.
    pub fn normalize(&self, path: &str, allow_root: bool) -> Result<String> {
        if path.contains('\0') {
            return Err("NUL in path".into());
        }
        let supplied = Path::new(path);
        if supplied
            .components()
            .any(|c| matches!(c, Component::ParentDir))
        {
            return Err(format!("parent traversal rejected: {path}"));
        }
        let relative = if supplied.is_absolute() {
            supplied
                .strip_prefix(&self.root)
                .map_err(|_| format!("path outside workspace: {path}"))?
        } else {
            supplied
        };
        let mut normalized = PathBuf::new();
        for component in relative.components() {
            match component {
                Component::CurDir => (),
                Component::Normal(name) if name != ".git" => normalized.push(name),
                _ => return Err(format!("path rejected: {path}")),
            }
        }
        if normalized.as_os_str().is_empty() && !allow_root {
            return Err(
                "file path required; workspace root is only valid for code_find paths".into(),
            );
        }
        normalized
            .to_str()
            .map(str::to_owned)
            .ok_or_else(|| "non UTF-8 path".into())
    }
    pub fn check_search_path(&self, path: &str) -> Result<()> {
        if path.is_empty() {
            return self.check_root();
        }
        let (dir, name) = self.parent(path)?;
        let file = open_at(&dir, &name, libc::O_RDONLY | libc::O_NONBLOCK, 0)
            .map_err(|e| format!("{path}: {e}"))?;
        let kind = io(file.metadata())?;
        if !kind.is_file() && !kind.is_dir() {
            return Err(format!(
                "{path}: search path requires regular file or directory"
            ));
        }
        Ok(())
    }
    /// Walk from the root so ancestor ignore files still apply to explicit scopes.
    pub fn search_walk(&self, paths: &[String]) -> Result<Walk> {
        let mut builder = WalkBuilder::new(&self.root);
        builder
            .hidden(true)
            .parents(false)
            .git_global(false)
            .require_git(false)
            .follow_links(false);
        // The callers validate every path, even those supplied alongside a root scope.
        if paths.is_empty() || paths.iter().any(String::is_empty) {
            return Ok(builder.filter_entry(|e| e.file_name() != ".git").build());
        }
        let root = self.root.clone();
        let root_fd = io(self.root_fd.try_clone())?;
        let scopes: Vec<_> = paths.iter().map(PathBuf::from).collect();
        Ok(builder
            .filter_entry(move |entry| {
                if entry.file_name() == ".git" {
                    return false;
                }
                // Preserve the caller's filename checks on entries we actually encounter.
                let Ok(path) = entry.path().strip_prefix(&root) else {
                    return true;
                };
                if path.to_str().is_none() {
                    return true;
                }
                let dir = entry.file_type().is_some_and(|t| t.is_dir());
                if scopes
                    .iter()
                    .any(|scope| path.starts_with(scope) || (dir && scope.starts_with(path)))
                {
                    return true;
                }
                // Pruning discards walkdir's queued open error. Its absolute
                // path can exceed PATH_MAX even when our relative probe succeeds.
                dir && (entry.path().as_os_str().len() >= libc::PATH_MAX as usize
                    || !can_open_directory(&root_fd, path))
            })
            .build())
    }
    pub fn parent(&self, path: &str) -> Result<(File, std::ffi::OsString)> {
        self.check_root()?;
        let path = PathBuf::from(self.normalize(path, false)?);
        let dir = open_directory(&self.root_fd, path.parent().unwrap())?;
        Ok((dir, path.file_name().unwrap().to_owned()))
    }
    pub fn read(&self, path: &str) -> Result<Source> {
        let (dir, name) = self.parent(path)?;
        let mut file = open_at(&dir, &name, libc::O_RDONLY | libc::O_NONBLOCK, 0)
            .map_err(|e| format!("{path}: {e}"))?;
        let before = io(file.metadata())?;
        if !before.is_file() || before.len() > MAX_FILE {
            return Err(format!("{path}: requires regular file <= {MAX_FILE} bytes"));
        }
        let mut bytes = Vec::new();
        io((&mut file).take(MAX_FILE + 1).read_to_end(&mut bytes))?;
        let after = io(file.metadata())?;
        if bytes.len() as u64 > MAX_FILE
            || before.len() != after.len()
            || before.mtime() != after.mtime()
            || before.mtime_nsec() != after.mtime_nsec()
            || before.ctime() != after.ctime()
            || before.ctime_nsec() != after.ctime_nsec()
        {
            return Err(format!("{path}: changed during read; retry"));
        }
        let (current_dir, current_name) = self.parent(path)?;
        let current = io(open_at(
            &current_dir,
            &current_name,
            libc::O_RDONLY | libc::O_NONBLOCK,
            0,
        )?
        .metadata())?;
        if current.dev() != after.dev()
            || current.ino() != after.ino()
            || current.ctime() != after.ctime()
            || current.ctime_nsec() != after.ctime_nsec()
        {
            return Err(format!("{path}: replaced during read; retry"));
        }
        let hash = digest(&bytes);
        let text = String::from_utf8(bytes).map_err(|_| format!("{path}: not UTF-8"))?;
        if text.contains('\0') {
            return Err(format!("{path}: binary NUL content"));
        }
        Ok(Source {
            text,
            hash,
            mode: before.mode() & 0o777,
            links: before.nlink(),
            identity: (before.dev(), before.ino()),
        })
    }
    pub fn stage(&self, path: &str, content: &[u8], mode: u32, serial: usize) -> Result<Staged> {
        let (dir, target) = self.parent(path)?;
        let temp =
            std::ffi::OsString::from(format!(".cami-code-tools-{}-{serial}", std::process::id()));
        let file = open_at(
            &dir,
            &temp,
            libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL,
            0o600,
        )?;
        let mut staged = Staged {
            dir,
            target,
            temp,
            published: false,
        };
        use std::{io::Write, os::unix::fs::PermissionsExt};
        let mut file = file;
        if let Err(e) = (|| {
            file.write_all(content)?;
            file.set_permissions(std::fs::Permissions::from_mode(mode))?;
            file.sync_all()
        })() {
            staged.cleanup();
            return Err(e.to_string());
        }
        Ok(staged)
    }
}
pub struct Staged {
    dir: File,
    target: std::ffi::OsString,
    temp: std::ffi::OsString,
    published: bool,
}
impl Staged {
    pub fn publish(&mut self) -> Result<()> {
        let temp = cstr(&self.temp)?;
        let target = cstr(&self.target)?;
        let status = unsafe {
            libc::renameat(
                self.dir.as_raw_fd(),
                temp.as_ptr(),
                self.dir.as_raw_fd(),
                target.as_ptr(),
            )
        };
        if status != 0 {
            return Err(std::io::Error::last_os_error().to_string());
        }
        self.published = true;
        io(self.dir.sync_all())
    }
    fn cleanup(&mut self) {
        if !self.published {
            if let Ok(temp) = cstr(&self.temp) {
                unsafe {
                    libc::unlinkat(self.dir.as_raw_fd(), temp.as_ptr(), 0);
                }
            }
        }
    }
}
impl Drop for Staged {
    fn drop(&mut self) {
        self.cleanup();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, os::unix::fs::symlink};

    #[test]
    fn directory_probe_rejects_symlinks_even_when_the_target_is_inside() {
        let d = tempfile::tempdir().unwrap();
        let root = File::open(d.path()).unwrap();
        fs::create_dir_all(d.path().join("src/pkg")).unwrap();
        symlink("src", d.path().join("alias")).unwrap();
        symlink("pkg", d.path().join("src/link")).unwrap();
        fs::write(d.path().join("src/file"), "").unwrap();

        assert!(can_open_directory(&root, Path::new("src/pkg")));
        for path in ["alias/pkg", "src/link", "src/file", "src/missing", "../src"] {
            assert!(!can_open_directory(&root, Path::new(path)), "{path}");
            assert!(open_directory(&root, Path::new(path)).is_err(), "{path}");
        }
    }
}
