//! Focus discovery uses the same local rule precedence as ignore::WalkBuilder.
//! Load the rules ourselves since the default loader follows symlinked rules.
use super::{io, open_at_io, File, Path, Read, Result, Workspace};
use ignore::gitignore::{Gitignore, GitignoreBuilder};
use std::{collections::BTreeSet, io::ErrorKind};
use walkdir::WalkDir;

const RULES: [&[&str]; 3] = [&[".ignore"], &[".gitignore"], &[".git", "info", "exclude"]];
const MAX_RULE_BYTES: u64 = 1024 * 1024;

fn rules(
    dir: &File,
    path: &Path,
    parts: &[&str],
    remaining: &mut u64,
) -> Result<Option<Gitignore>> {
    let mut next;
    let mut parent = dir;
    for &name in parts {
        // A worktree's .git file is not a directory. Do not follow gitdir
        // redirects or look for rules outside the workspace.
        let f = match open_at_io(parent, name.as_ref(), libc::O_RDONLY | libc::O_NONBLOCK, 0) {
            Ok(f) => f,
            Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
            Err(e) => return Err(format!("cannot load {} rules: {e}", parts.join("/"))),
        };
        let meta = io(f.metadata())?;
        if name == ".git" && meta.is_file() {
            return Ok(None);
        }
        if name == ".git" || name == "info" {
            if !meta.is_dir() {
                return Err("invalid git exclude directory".into());
            }
            next = f;
            parent = &next;
            continue;
        }
        if !meta.is_file() || meta.len() > *remaining {
            return Err("expected regular ignore rules within 1 MiB total".into());
        }
        let mut text = String::new();
        let size = io(f.take(*remaining + 1).read_to_string(&mut text))? as u64;
        if size != meta.len() || size > *remaining {
            return Err("ignore rules changed during discovery".into());
        }
        *remaining -= size;
        let mut builder = GitignoreBuilder::new(path);
        for line in text.trim_start_matches('\u{feff}').lines() {
            builder.add_line(None, line).map_err(|e| e.to_string())?;
        }
        return builder.build().map(Some).map_err(|e| e.to_string());
    }
    Ok(None)
}

impl Workspace {
    pub(crate) fn focus_files(&self) -> Result<BTreeSet<String>> {
        self.check_root()?;
        let mut files = BTreeSet::new();
        let mut matchers: [Vec<(usize, Gitignore)>; 3] = Default::default();
        let mut remaining = MAX_RULE_BYTES;
        let mut visited = 0;
        let mut walk = WalkDir::new(&self.root)
            .follow_root_links(false)
            .into_iter();
        while let Some(item) = walk.next() {
            let entry = item.map_err(|e| e.to_string())?;
            let path = entry.path();
            let depth = entry.depth();
            let is_dir = entry.file_type().is_dir();
            for stack in &mut matchers {
                while stack.last().is_some_and(|(level, _)| *level >= depth) {
                    stack.pop();
                }
            }
            if depth > 0
                && (entry.file_name().as_encoded_bytes().starts_with(b".")
                    || matchers
                        .iter()
                        .flat_map(|stack| stack.iter().rev())
                        .map(|(_, rules)| rules.matched(path, is_dir))
                        .find(|m| !m.is_none())
                        .is_some_and(|m| m.is_ignore()))
            {
                if is_dir {
                    walk.skip_current_dir();
                }
                continue;
            }
            if is_dir {
                let (dir, _) =
                    self.parent(path.join(".ignore").to_str().ok_or("non UTF-8 directory")?)?;
                for (i, names) in RULES.iter().enumerate() {
                    if let Some(rules) = rules(&dir, path, names, &mut remaining)? {
                        matchers[i].push((depth, rules));
                    }
                }
            } else if entry.file_type().is_file() {
                visited += 1;
                if visited > 20000 {
                    return Err("code_focus exceeds 20000 files. Use code_context with restricted paths or code_read for known files.".into());
                }
                let rel = path
                    .strip_prefix(&self.root)
                    .map_err(|e| e.to_string())?
                    .to_str()
                    .ok_or("non UTF-8 filename")?;
                if rel.ends_with(".py") || rel.ends_with(".pyi") {
                    files.insert(rel.to_owned());
                }
            }
        }
        self.check_root()?;
        Ok(files)
    }
}
