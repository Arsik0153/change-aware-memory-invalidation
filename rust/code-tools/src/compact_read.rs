//! Context-profile literal reads through the same self-contained evidence format.
use super::*;
use crate::evidence::{Block, Unit};
use std::collections::BTreeMap;
const READ_BYTES: usize = 16 * 1024 * 1024;
fn block(
    path: &str,
    source: &crate::workspace::Source,
    (start, end): (usize, usize),
    first: usize,
    last: usize,
    file_lines: usize,
    raw: bool,
) -> Block {
    Block {
        path: path.into(),
        hash: source.hash.clone(),
        start,
        end,
        first_line: first,
        last_line: last,
        file_lines,
        whole_file: start == 0 && end == source.text.len(),
        eof: end == source.text.len(),
        label: if raw { "raw" } else { "source" }.into(),
        definition: false,
        source: source.text[start..end].into(),
        omitted: false,
    }
}
fn unit(block: Block) -> Unit {
    Unit {
        label: String::new(),
        blocks: vec![block],
    }
}
pub(super) fn run(workspace: &Workspace, args: Value) -> Result<Value> {
    let mut key_args = args.clone();
    key_args
        .as_object_mut()
        .ok_or("arguments must be object")?
        .remove("cursor");
    let a: Read = parse(args)?;
    limit(a.max_bytes)?;
    if a.view != View::Lines {
        return Err(
            "compact read preserves literal ranges; use code_context for definitions".into(),
        );
    }
    if a.files.is_empty() || a.files.len() > 32 {
        return Err("files must contain 1..32 entries".into());
    }
    let mut sources = BTreeMap::new();
    let mut size = 0;
    let mut units = Vec::new();
    for mut spec in a.files {
        spec.path = workspace.normalize(&spec.path, false)?;
        if !sources.contains_key(&spec.path) {
            let source = workspace.read(&spec.path)?;
            size += source.text.len();
            if size > READ_BYTES {
                return Err("read exceeds 16 MiB call budget; split files across calls".into());
            }
            sources.insert(spec.path.clone(), source);
        }
        let source = &sources[&spec.path];
        if spec
            .expected_sha256
            .as_ref()
            .map(|h| h != &source.hash)
            .unwrap_or(false)
        {
            return Err(format!(
                "{}: stale expected_sha256; reread without expectation",
                spec.path
            ));
        }
        if spec.raw {
            if spec.start_line != 1 || spec.end_line != usize::MAX {
                return Err("raw cannot combine with line bounds".into());
            }
            let file_lines = source.text.split_inclusive('\n').count();
            let raw_unit = |start, end| {
                unit(block(
                    &spec.path,
                    source,
                    (start, end),
                    0,
                    0,
                    file_lines,
                    true,
                ))
            };
            let mut start = 0;
            loop {
                let mut end = (start + a.max_bytes.saturating_sub(spec.path.len() + 400).max(4))
                    .min(source.text.len());
                while !source.text.is_char_boundary(end) {
                    end -= 1;
                }
                let mut item = raw_unit(start, end);
                while crate::evidence::full_size(&item) > a.max_bytes && end > start {
                    end -= 1;
                    while !source.text.is_char_boundary(end) {
                        end -= 1;
                    }
                    item = raw_unit(start, end);
                }
                if crate::evidence::full_size(&item) > a.max_bytes
                    || (end == start && start < source.text.len())
                {
                    return Err("raw header exceeds budget; increase max_bytes".into());
                }
                units.push(item);
                start = end;
                if start == source.text.len() {
                    break;
                }
            }
        } else {
            let lines = line_ranges(&source.text);
            if spec.start_line == 0
                || spec.end_line < spec.start_line
                || spec.start_line > lines.len().max(1)
            {
                return Err(format!(
                    "{}: invalid line range ({} lines)",
                    spec.path,
                    lines.len()
                ));
            }
            let mut at = (spec.start_line - 1).min(lines.len());
            let end = spec.end_line.min(lines.len());
            if at == end {
                units.push(unit(block(
                    &spec.path,
                    source,
                    (source.text.len(), source.text.len()),
                    if lines.is_empty() { 0 } else { at + 1 },
                    end,
                    lines.len(),
                    false,
                )));
            }
            while at < end {
                let mut next = at + 1;
                let mut item = unit(block(
                    &spec.path,
                    source,
                    lines[at],
                    at + 1,
                    next,
                    lines.len(),
                    false,
                ));
                if crate::evidence::full_size(&item) > a.max_bytes {
                    return Err(format!(
                        "{}:{} exceeds line budget; use raw=true",
                        spec.path,
                        at + 1
                    ));
                }
                while next < end
                    && lines[next].1 - lines[at].0
                        <= a.max_bytes.saturating_sub(spec.path.len() + 400)
                {
                    next += 1;
                }
                item = unit(block(
                    &spec.path,
                    source,
                    (lines[at].0, lines[next - 1].1),
                    at + 1,
                    next,
                    lines.len(),
                    false,
                ));
                while crate::evidence::full_size(&item) > a.max_bytes && next > at + 1 {
                    next -= 1;
                    item = unit(block(
                        &spec.path,
                        source,
                        (lines[at].0, lines[next - 1].1),
                        at + 1,
                        next,
                        lines.len(),
                        false,
                    ));
                }
                units.push(item);
                at = next;
            }
        }
    }
    let mut readset = String::new();
    for (path, source) in &sources {
        if workspace.read(path)?.hash != source.hash {
            return Err("source changed while reading; retry".into());
        }
        readset.push_str(&format!("{}:{}:{}", path.len(), path, source.hash));
    }
    let key = digest(
        format!(
            "{}:compact-read/1:{READ_BYTES}:{key_args}",
            env!("CARGO_PKG_VERSION")
        )
        .as_bytes(),
    );
    crate::evidence::page(
        &units,
        a.cursor.as_deref(),
        a.max_bytes,
        &key,
        &digest(readset.as_bytes()),
    )
}
