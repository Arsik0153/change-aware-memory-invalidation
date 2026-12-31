//! Durable immutable exchange records. References are root-bound bearer capabilities.
use crate::workspace::{digest, Result, Workspace};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt},
    },
    path::{Path, PathBuf},
};
const QUOTA: u64 = 256 * 1024 * 1024;
const MAX_RECORD: usize = 8 * 1024 * 1024;
const MAX_OBJECTS: usize = 4096;
const SCHEMA: &str = "cami-exchange-archive/1";
pub struct Archive {
    root: PathBuf,
    dir: File,
    key: [u8; 32],
    workspace: PathBuf,
    identity: (u64, u64),
    quota: u64,
}
struct Lock<'a>(&'a File);
impl Drop for Lock<'_> {
    fn drop(&mut self) {
        unsafe {
            libc::flock(self.0.as_raw_fd(), libc::LOCK_UN);
        }
    }
}
fn lock(file: &File) -> Result<Lock<'_>> {
    if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX) } != 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    Ok(Lock(file))
}
fn name(value: &str) -> Result<std::ffi::CString> {
    std::ffi::CString::new(value).map_err(|e| e.to_string())
}
fn random() -> Result<[u8; 32]> {
    let mut bytes = [0; 32];
    File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut bytes))
        .map_err(|e| e.to_string())?;
    Ok(bytes)
}
fn open_at(dir: &File, filename: &str, flags: i32) -> Result<File> {
    let filename = name(filename)?;
    let fd = unsafe {
        libc::openat(
            dir.as_raw_fd(),
            filename.as_ptr(),
            flags | libc::O_CLOEXEC | libc::O_NOFOLLOW,
            0o600,
        )
    };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    Ok(unsafe { File::from_raw_fd(fd) })
}
impl Archive {
    pub fn open(path: &Path, workspace: &Workspace) -> Result<Self> {
        if !path.is_absolute() {
            return Err("history root must be absolute".into());
        }
        // Configuration must not redirect the private store through a symlink.
        let mut prefix = PathBuf::new();
        for part in path.components() {
            prefix.push(part);
            match fs::symlink_metadata(&prefix) {
                Ok(m) if m.file_type().is_symlink() => {
                    return Err("history root contains a symlink".into())
                }
                Ok(_) => (),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
                Err(e) => return Err(e.to_string()),
            }
        }
        if path.starts_with(&workspace.root) {
            return Err("history root must be outside workspace".into());
        }
        if !path.exists() {
            fs::create_dir_all(path).map_err(|e| e.to_string())?;
            fs::set_permissions(path, fs::Permissions::from_mode(0o700))
                .map_err(|e| e.to_string())?;
        }
        let root = fs::canonicalize(path).map_err(|e| e.to_string())?;
        if root.starts_with(&workspace.root) {
            return Err("history root must be outside workspace".into());
        }
        let dir = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
            .open(&root)
            .map_err(|e| e.to_string())?;
        let metadata = dir.metadata().map_err(|e| e.to_string())?;
        if metadata.mode() & 0o077 != 0 || metadata.uid() != unsafe { libc::geteuid() } {
            return Err("history root must be owner-only and owned by service user".into());
        }
        let guard = lock(&dir)?;
        let key = match open_at(&dir, "key", libc::O_RDONLY) {
            Ok(file) => {
                let mut b = Vec::new();
                file.take(33)
                    .read_to_end(&mut b)
                    .map_err(|e| e.to_string())?;
                b.try_into().map_err(|_| "invalid history key")?
            }
            Err(_) => {
                if fs::read_dir(&root).map_err(|e| e.to_string())?.any(|e| {
                    e.ok()
                        .map(|e| e.file_name().to_string_lossy().ends_with(".json"))
                        .unwrap_or(true)
                }) {
                    return Err("history key unavailable; existing records preserved".into());
                }
                let b = random()?;
                let mut file = open_at(&dir, "key", libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL)?;
                file.write_all(&b)
                    .and_then(|_| file.sync_all())
                    .map_err(|e| e.to_string())?;
                dir.sync_all().map_err(|e| e.to_string())?;
                b
            }
        };
        drop(guard);
        Ok(Self {
            root,
            dir,
            key,
            workspace: workspace.root.clone(),
            identity: (metadata.dev(), metadata.ino()),
            quota: QUOTA,
        })
    }
    #[cfg(test)]
    pub(crate) fn set_test_quota(&mut self, bytes: u64) {
        self.quota = bytes;
    }
    fn validate(&self) -> Result<()> {
        let metadata = fs::symlink_metadata(&self.root).map_err(|e| e.to_string())?;
        if metadata.file_type().is_symlink()
            || (metadata.dev(), metadata.ino()) != self.identity
            || metadata.mode() & 0o077 != 0
            || metadata.uid() != unsafe { libc::geteuid() }
        {
            return Err("history root replaced".into());
        }
        let mut key = Vec::new();
        open_at(&self.dir, "key", libc::O_RDONLY)?
            .take(33)
            .read_to_end(&mut key)
            .map_err(|e| e.to_string())?;
        if key != self.key {
            return Err("history key changed".into());
        }
        Ok(())
    }
    pub fn namespace(&self) -> String {
        self.reference(
            &serde_json::to_vec(&json!(["history-namespace/1", self.root, self.workspace]))
                .unwrap(),
        )
    }
    fn reference(&self, bytes: &[u8]) -> String {
        let mut hash = Sha256::new();
        hash.update(self.key);
        hash.update(bytes);
        format!("{:x}", hash.finalize())
    }
    pub fn put(&self, session: &str, value: Value) -> Result<String> {
        self.validate()?;
        if !session.starts_with("ses_") || session.len() > 128 {
            return Err("invalid archive session".into());
        }
        let payload =
            json!({"schema":SCHEMA,"workspace":self.workspace,"session_id":session,"value":value});
        let bytes = serde_json::to_vec(&payload).map_err(|e| e.to_string())?;
        if bytes.len() > MAX_RECORD {
            return Err("history record exceeds 8 MiB".into());
        }
        let reference = self.reference(&bytes);
        let filename = format!("{reference}.json");
        let _guard = lock(&self.dir)?;
        if open_at(&self.dir, &filename, libc::O_RDONLY).is_ok() {
            self.get(&reference)?;
            return Ok(reference);
        }
        let mut size = 0u64;
        let mut count = 0;
        for entry in fs::read_dir(&self.root).map_err(|e| e.to_string())? {
            let entry = entry.map_err(|e| e.to_string())?;
            let metadata = entry.metadata().map_err(|e| e.to_string())?;
            if !metadata.is_file() {
                return Err("unexpected history entry".into());
            }
            size = size.saturating_add(metadata.len());
            // Match Path::extension without building the full path for every
            // entry. A file named ".json" has no extension.
            let name = entry.file_name();
            const SUFFIX: &[u8] = b".json";
            count +=
                usize::from(name.len() > SUFFIX.len() && name.as_encoded_bytes().ends_with(SUFFIX));
        }
        if count >= MAX_OBJECTS || size.saturating_add(bytes.len() as u64) > self.quota {
            return Err("history quota reached; no records evicted".into());
        }
        let temporary = format!("tmp-{}-{}", std::process::id(), digest(&random()?));
        let mut file = open_at(
            &self.dir,
            &temporary,
            libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL,
        )?;
        let written = file
            .write_all(&bytes)
            .and_then(|_| file.sync_all())
            .map_err(|e| e.to_string());
        if written.is_ok() {
            let old = name(&temporary)?;
            let new = name(&filename)?;
            if unsafe {
                libc::linkat(
                    self.dir.as_raw_fd(),
                    old.as_ptr(),
                    self.dir.as_raw_fd(),
                    new.as_ptr(),
                    0,
                )
            } != 0
            {
                let error = std::io::Error::last_os_error().to_string();
                let _ = unsafe { libc::unlinkat(self.dir.as_raw_fd(), old.as_ptr(), 0) };
                return Err(error);
            }
        }
        let temporary = name(&temporary)?;
        unsafe { libc::unlinkat(self.dir.as_raw_fd(), temporary.as_ptr(), 0) };
        written?;
        self.dir.sync_all().map_err(|e| e.to_string())?;
        self.get(&reference)?;
        Ok(reference)
    }
    pub fn get(&self, reference: &str) -> Result<Value> {
        self.validate()?;
        if reference.len() != 64
            || !reference
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        {
            return Err("invalid history reference".into());
        }
        let file = open_at(&self.dir, &format!("{reference}.json"), libc::O_RDONLY)?;
        let metadata = file.metadata().map_err(|e| e.to_string())?;
        if !metadata.is_file() || metadata.len() > MAX_RECORD as u64 {
            return Err("invalid history record".into());
        }
        let mut bytes = Vec::new();
        file.take(MAX_RECORD as u64 + 1)
            .read_to_end(&mut bytes)
            .map_err(|e| e.to_string())?;
        if self.reference(&bytes) != reference {
            return Err("history integrity check failed; no live-source substitution".into());
        }
        let record: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
        if record["schema"] != SCHEMA || record["workspace"] != json!(self.workspace) {
            return Err("history record binding mismatch".into());
        }
        Ok(record)
    }
    pub fn read(&self, args: Value) -> Result<Value> {
        #[derive(serde::Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            #[serde(rename = "ref")]
            reference: String,
            #[serde(default = "default_budget")]
            max_bytes: usize,
            cursor: Option<String>,
        }
        fn default_budget() -> usize {
            16000
        }
        let args: Args = serde_json::from_value(args).map_err(|e| e.to_string())?;
        if !(512..=131072).contains(&args.max_bytes) {
            return Err("max_bytes must be 512..131072".into());
        }
        let record = self.get(&args.reference)?;
        let bytes = serde_json::to_string(&record).map_err(|e| e.to_string())?;
        let hash = digest(bytes.as_bytes());
        let key = digest(
            format!(
                "history-read/1:{}:{}:{}",
                env!("CARGO_PKG_VERSION"),
                args.reference,
                args.max_bytes
            )
            .as_bytes(),
        );
        let offset = if let Some(cursor) = args.cursor {
            let fields: Vec<_> = cursor.split(':').collect();
            if fields.len() != 3 || fields[0] != key || fields[1] != hash {
                return Err("mismatched history cursor".into());
            }
            fields[2]
                .parse::<usize>()
                .map_err(|_| "invalid history cursor")?
        } else {
            0
        };
        if offset > bytes.len() || !bytes.is_char_boundary(offset) {
            return Err("history cursor outside UTF-8 record".into());
        }
        let mut end = (offset + args.max_bytes).min(bytes.len());
        while !bytes.is_char_boundary(end) {
            end -= 1;
        }
        Ok(
            json!({"text":&bytes[offset..end],"returned":end-offset,"total":bytes.len(),"continuation":if end<bytes.len(){Some(format!("{key}:{hash}:{end}"))}else{None},"history":{"reference":args.reference,"historical":true,"format":SCHEMA,"record_sha256":hash,"bytes":[offset,end],"record_bytes":bytes.len(),"current_source":false,"automatic_execution":false}}),
        )
    }
}
