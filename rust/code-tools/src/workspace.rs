//! Linux descriptor-relative access: symlink components are never followed.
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
    open_at_io(parent, name, flags, mode).map_err(|e| e.to_string())
}
fn open_at_io(
    parent: &File,
    name: &std::ffi::OsStr,
    flags: i32,
    mode: u32,
) -> std::io::Result<File> {
    let name = cstr(name).map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidInput, e))?;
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
        Err(std::io::Error::last_os_error())
    } else {
        Ok(unsafe { File::from_raw_fd(fd) })
    }
}
fn optional_open_at(parent: &File, name: &std::ffi::OsStr, flags: i32) -> Result<Option<File>> {
    match open_at_io(parent, name, flags, 0) {
        Ok(file) => Ok(Some(file)),
        Err(error) if error.raw_os_error() == Some(libc::ENOENT) => Ok(None),
        Err(error) => Err(error.to_string()),
    }
}
fn io<T>(r: std::io::Result<T>) -> Result<T> {
    r.map_err(|e| e.to_string())
}
pub struct Workspace {
    pub root: PathBuf,
    root_fd: File,
}
pub struct Source {
    pub text: String,
    pub line_count: usize,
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
    pub fn parent(&self, path: &str) -> Result<(File, std::ffi::OsString)> {
        self.optional_parent(path)?
            .ok_or_else(|| format!("{path}: No such file or directory"))
    }
    fn optional_parent(&self, path: &str) -> Result<Option<(File, std::ffi::OsString)>> {
        self.check_root()?;
        let path = PathBuf::from(self.normalize(path, false)?);
        let mut dir = io(self.root_fd.try_clone())?;
        let parts: Vec<_> = path.components().collect();
        for part in &parts[..parts.len() - 1] {
            let Some(next) =
                optional_open_at(&dir, part.as_os_str(), libc::O_RDONLY | libc::O_DIRECTORY)?
            else {
                return Ok(None);
            };
            dir = next;
        }
        Ok(Some((dir, parts.last().unwrap().as_os_str().to_owned())))
    }
    pub fn read(&self, path: &str) -> Result<Source> {
        self.read_optional(path)?
            .ok_or_else(|| format!("{path}: No such file or directory"))
    }
    /// Only descriptor-relative ENOENT is recoverable; all security and content checks stay fatal.
    pub fn read_optional(&self, path: &str) -> Result<Option<Source>> {
        self.read_optional_inner(path, None, None)
    }
    /// Charge regular-file bytes before reading, including invalid UTF-8/binary bodies.
    pub fn read_budgeted(&self, path: &str, remaining: &mut usize) -> Result<Source> {
        self.read_optional_inner(path, Some(remaining), None)?
            .ok_or_else(|| format!("{path}: No such file or directory"))
    }
    /// Also fingerprint excluded content for bounded discovery. Existing read errors are unchanged.
    pub(crate) fn read_observed(
        &self,
        path: &str,
        budget: Option<&mut usize>,
        fingerprint: &mut Option<String>,
    ) -> Result<Source> {
        *fingerprint = None;
        self.read_optional_inner(path, budget, Some(fingerprint))?
            .ok_or_else(|| format!("{path}: No such file or directory"))
    }
    fn read_optional_inner(
        &self,
        path: &str,
        budget: Option<&mut usize>,
        fingerprint: Option<&mut Option<String>>,
    ) -> Result<Option<Source>> {
        let Some((dir, name)) = self.optional_parent(path)? else {
            return Ok(None);
        };
        let Some(mut file) = optional_open_at(&dir, &name, libc::O_RDONLY | libc::O_NONBLOCK)
            .map_err(|e| format!("{path}: {e}"))?
        else {
            return Ok(None);
        };
        let before = io(file.metadata())?;
        if !before.is_file() || before.len() > MAX_FILE {
            if let Some(out) = fingerprint {
                *out = Some(format!(
                    "metadata:{}:{}:{}:{}:{}:{}:{}:{}",
                    before.dev(),
                    before.ino(),
                    before.mode(),
                    before.len(),
                    before.mtime(),
                    before.mtime_nsec(),
                    before.ctime(),
                    before.ctime_nsec()
                ));
            }
            return Err(format!("{path}: requires regular file <= {MAX_FILE} bytes"));
        }
        if let Some(remaining) = budget {
            let size = before.len() as usize;
            if size > *remaining {
                return Err(format!("{path}: scan byte budget exhausted"));
            }
            *remaining -= size;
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
        if let Some(out) = fingerprint {
            *out = Some(format!("content:{hash}"));
        }
        let text = String::from_utf8(bytes).map_err(|_| format!("{path}: not UTF-8"))?;
        if text.contains('\0') {
            return Err(format!("{path}: binary NUL content"));
        }
        let line_count = text.split_inclusive('\n').count();
        Ok(Some(Source {
            text,
            line_count,
            hash,
            mode: before.mode() & 0o777,
            links: before.nlink(),
            identity: (before.dev(), before.ino()),
        }))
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
