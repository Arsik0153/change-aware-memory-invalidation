use crate::{
    context::{Rendered, View},
    syntax::Resolver,
    workspace::{digest, Result, Workspace},
};
use ignore::WalkBuilder;
use regex::RegexBuilder;
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, path::Path};

pub(crate) const SMALL_FILE_BYTES: usize = 2048;
const MAX_EXPANSION_BYTES: usize = 4096;
// Header reservations include digest, exact range/bytes and complete/eof markers.
const READ_HEADER_BYTES: usize = 224;
pub(crate) const FIND_HEADER_BYTES: usize = 256;

fn budget() -> usize {
    16000
}
fn max_results() -> usize {
    20
}
fn context() -> usize {
    3
}
fn end_line() -> usize {
    usize::MAX
}
fn limit(v: usize) -> Result<usize> {
    if (512..=131072).contains(&v) {
        Ok(v)
    } else {
        Err("max_bytes must be 512..131072".into())
    }
}
fn parse<T: serde::de::DeserializeOwned>(v: Value) -> Result<T> {
    serde_json::from_value(v).map_err(|e| e.to_string())
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Find {
    #[serde(default)]
    view: View,
    #[serde(default)]
    queries: Vec<String>,
    #[serde(default)]
    paths: Vec<String>,
    #[serde(default)]
    regex: bool,
    #[serde(default)]
    ignore_case: bool,
    #[serde(default = "context")]
    context: usize,
    #[serde(default = "max_results")]
    max_results: usize,
    #[serde(default = "budget")]
    max_bytes: usize,
    cursor: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Read {
    #[serde(default = "crate::context::lines_view")]
    view: View,
    files: Vec<ReadFile>,
    #[serde(default = "budget")]
    max_bytes: usize,
    cursor: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ReadFile {
    path: String,
    #[serde(default = "one")]
    start_line: usize,
    #[serde(default = "end_line")]
    end_line: usize,
    #[serde(default)]
    raw: bool,
    expected_sha256: Option<String>,
}
fn one() -> usize {
    1
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Apply {
    files: Vec<EditFile>,
    #[serde(default)]
    preview_bytes: usize,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct EditFile {
    path: String,
    expected_sha256: String,
    replacements: Vec<Replacement>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Replacement {
    old: String,
    new: String,
}

pub(crate) fn line_ranges(text: &str) -> Vec<(usize, usize)> {
    let mut start = 0;
    text.split_inclusive('\n')
        .map(|s| {
            let p = (start, start + s.len());
            start += s.len();
            p
        })
        .collect()
}
pub(crate) fn window(
    path: &str,
    hash: &str,
    text: &str,
    ranges: &[(usize, usize)],
    start: usize,
    end: usize,
) -> String {
    let bytes = if start < end {
        &text[ranges[start].0..ranges[end - 1].1]
    } else {
        ""
    };
    format!(
        "{path}:{}-{} sha256={hash} bytes={} final_newline={} complete_file={} eof={} file_lines={}\n{bytes}{}",
        start + 1,
        end,
        bytes.len(),
        bytes.ends_with('\n'),
        start==0 && end==ranges.len(),
        end==ranges.len(),
        ranges.len(),
        if bytes.ends_with('\n') { "" } else { "\n" }
    )
}
fn offset(cursor: Option<&str>, key: &str, revision: &str) -> Result<usize> {
    match cursor {
        None => Ok(0),
        Some(c) => {
            let fields: Vec<_> = c.split(':').collect();
            if fields.len() != 3 || fields[0] != key || fields[1] != revision {
                return Err("stale or mismatched cursor; restart without cursor".into());
            }
            fields[2].parse().map_err(|_| "invalid cursor".into())
        }
    }
}
pub(crate) fn page(
    units: &[String],
    priorities: &[u8],
    cursor: Option<&str>,
    take: usize,
    max_bytes: usize,
    key: &str,
    source_revision: &str,
    mut extra: Value,
) -> Result<Value> {
    // Parser limits may produce a different fallback plan on identical bytes.
    // Bind offsets to the actual ordered results, not just the input snapshot.
    let mut hasher = Sha256::new();
    hasher.update(source_revision.as_bytes());
    for (i, unit) in units.iter().enumerate() {
        hasher.update([priorities.get(i).copied().unwrap_or(0)]);
        hasher.update((unit.len() as u64).to_le_bytes());
        hasher.update(unit.as_bytes());
    }
    let revision = format!("{:x}", hasher.finalize());
    let offset = offset(cursor, key, &revision)?;
    if offset > units.len() {
        return Err("cursor outside results".into());
    }
    let priority = priorities.get(offset).copied().unwrap_or(0);
    let group_end = (offset..units.len())
        .find(|i| priorities.get(*i).copied().unwrap_or(0) != priority)
        .unwrap_or(units.len());
    extra["deferred_results"] = json!(units.len() - group_end);
    let mut end = offset;
    let mut text = String::new();
    while end < group_end && end - offset < take {
        if text.len() + units[end].len() > max_bytes {
            break;
        }
        text.push_str(&units[end]);
        end += 1;
    }
    if end == offset && end < units.len() {
        return Err("one complete result exceeds max_bytes; increase it, reduce context, or use code_read raw for that file".into());
    }
    Ok(
        json!({"text":text,"returned":end-offset,"total":units.len(),"continuation":if end<units.len(){Some(format!("{key}:{revision}:{end}"))}else{None},"details":extra}),
    )
}
pub fn find(workspace: &Workspace, args: Value) -> Result<Value> {
    let mut key_args = args.clone();
    key_args
        .as_object_mut()
        .ok_or("arguments must be object")?
        .remove("cursor");
    let key = digest(format!("{}:syntax:{}:small-file/1:{SMALL_FILE_BYTES}:{MAX_EXPANSION_BYTES}:{READ_HEADER_BYTES}:{FIND_HEADER_BYTES}:{key_args}", env!("CARGO_PKG_VERSION"),crate::syntax::RULE).as_bytes());
    let mut a: Find = parse(args)?;
    limit(a.max_bytes)?;
    workspace.check_root()?;
    if a.queries.len() > 8 || a.context > 30 || a.max_results == 0 || a.max_results > 200 {
        return Err("queries <=8, context <=30, max_results 1..200 required".into());
    }
    let patterns: Vec<_> = a
        .queries
        .iter()
        .map(|q| {
            if q.is_empty() || q.len() > 512 {
                return Err("query must contain 1..512 bytes".into());
            }
            RegexBuilder::new(&if a.regex { q.clone() } else { regex::escape(q) })
                .case_insensitive(a.ignore_case)
                .multi_line(true)
                .size_limit(1024 * 1024)
                .build()
                .map_err(|e| e.to_string())
        })
        .collect::<Result<_>>()?;
    a.paths = a
        .paths
        .iter()
        .map(|p| workspace.normalize(p, true))
        .collect::<Result<_>>()?;
    for path in &a.paths {
        workspace.check_search_path(path)?;
    }
    let mut paths = Vec::new();
    for entry in WalkBuilder::new(&workspace.root)
        .hidden(true)
        .parents(false)
        .git_global(false)
        .require_git(false)
        .follow_links(false)
        .filter_entry(|e| e.file_name() != ".git")
        .build()
    {
        let entry = entry.map_err(|e| format!("directory walk: {e}"))?;
        if !entry.file_type().map(|t| t.is_file()).unwrap_or(false) {
            continue;
        }
        let rel = entry
            .path()
            .strip_prefix(&workspace.root)
            .map_err(|e| e.to_string())?
            .to_str()
            .ok_or("non UTF-8 filename")?
            .to_owned();
        if !a.paths.is_empty()
            && !a
                .paths
                .iter()
                .any(|p| p.is_empty() || rel == *p || Path::new(&rel).starts_with(p))
        {
            continue;
        }
        paths.push(rel);
        if paths.len() > 20000 {
            return Err("search exceeds 20000 files; restrict paths".into());
        }
    }
    paths.sort();
    let mut ranked: Vec<Rendered> = Vec::new();
    let mut matched_lines = 0usize;
    let mut rendered_bytes = 0usize;
    let mut resolver = Resolver::default();
    let mut revision = String::new();
    let mut skipped = Vec::new();
    let mut scanned = 0usize;
    let mut expansion_left = MAX_EXPANSION_BYTES.min(a.max_bytes / 2);
    for path in paths {
        let source = match workspace.read(&path) {
            Ok(s) => s,
            Err(e)
                if e.contains("not UTF-8")
                    || e.contains("binary NUL")
                    || e.contains("requires regular file <=") =>
            {
                skipped.push(json!({"path":path,"reason":e}));
                continue;
            }
            Err(e) => return Err(e),
        };
        scanned += source.text.len();
        if scanned > 64 * 1024 * 1024 {
            return Err("search exceeds 64MiB; restrict paths".into());
        }
        revision.push_str(&format!("{}:{}:{}\n", path.len(), path, source.hash));
        if patterns.is_empty() {
            ranked.push(Rendered {
                priority: 0,
                text: format!("{path} bytes={}\n", source.text.len()),
            });
            continue;
        }
        let (rendered, count) = crate::context::find_file(
            &mut resolver,
            &path,
            &source.hash,
            &source.text,
            &patterns,
            &a.queries,
            a.ignore_case,
            a.view,
            a.context,
            a.max_bytes,
            &mut expansion_left,
        )?;
        matched_lines += count;
        rendered_bytes += rendered.iter().map(|r| r.text.len()).sum::<usize>();
        ranked.extend(rendered);
        if rendered_bytes > 64 * 1024 * 1024 {
            return Err("rendered context exceeds 64MiB; restrict paths/queries".into());
        }
        if ranked.len() > 20000 {
            return Err("search exceeds 20000 windows; restrict paths/queries".into());
        }
    }
    // Skipped inputs are part of the cursor version, too.
    revision.push_str(&serde_json::to_string(&skipped).map_err(|e| e.to_string())?);
    let skipped_count = skipped.len();
    skipped.truncate(10);
    let revision = digest(revision.as_bytes());
    ranked.sort_by_key(|r| r.priority);
    let priorities: Vec<_> = ranked.iter().map(|r| r.priority).collect();
    let units: Vec<_> = ranked.into_iter().map(|r| r.text).collect();
    page(
        &units,
        &priorities,
        a.cursor.as_deref(),
        a.max_results,
        a.max_bytes,
        &key,
        &revision,
        json!({"scanned_bytes":scanned,"matched_lines":matched_lines,"skipped_count":skipped_count,"skipped_first_10":skipped,
            "ignore":"gitignore + .ignore, hidden excluded; explicit code_read can read ignored paths","queries":a.queries}),
    )
}

pub fn read(workspace: &Workspace, args: Value) -> Result<Value> {
    let mut key_args = args.clone();
    key_args
        .as_object_mut()
        .ok_or("arguments must be object")?
        .remove("cursor");
    let key = digest(format!("{}:syntax:{}:small-file/1:{SMALL_FILE_BYTES}:{MAX_EXPANSION_BYTES}:{READ_HEADER_BYTES}:{FIND_HEADER_BYTES}:{key_args}", env!("CARGO_PKG_VERSION"),crate::syntax::RULE).as_bytes());
    let a: Read = parse(args)?;
    limit(a.max_bytes)?;
    if a.files.is_empty() || a.files.len() > 32 {
        return Err("files must contain 1..32 entries".into());
    }
    let mut resolver = Resolver::default();
    let mut units = Vec::new();
    let mut revision = String::new();
    for mut spec in a.files {
        spec.path = workspace.normalize(&spec.path, false)?;
        let source = workspace.read(&spec.path)?;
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
        revision.push_str(&source.hash);
        if spec.raw {
            if a.view != View::Lines {
                return Err("raw requires view=lines".into());
            }
            if spec.start_line != 1 || spec.end_line != usize::MAX {
                return Err("raw cannot combine with line bounds".into());
            }
            // Independent UTF-8 byte chunks; exact bytes stay in text, ranges are half-open.
            let chunk_size = a
                .max_bytes
                .saturating_sub(spec.path.len() + READ_HEADER_BYTES);
            if chunk_size < 4 {
                return Err("path header exceeds raw chunk budget; increase max_bytes".into());
            }
            let total_lines = source.text.split_inclusive('\n').count();
            let mut start = 0;
            while start < source.text.len() {
                let mut end = (start + chunk_size).min(source.text.len());
                while !source.text.is_char_boundary(end) {
                    end -= 1;
                }
                units.push(format!(
                    "{} bytes={start}..{end} sha256={} complete_file={} eof={} file_lines={}\n{}",
                    spec.path,
                    source.hash,
                    start == 0 && end == source.text.len(),
                    end == source.text.len(),
                    total_lines,
                    &source.text[start..end]
                ));
                start = end;
            }
            if source.text.is_empty() {
                units.push(format!(
                    "{} bytes=0..0 sha256={} complete_file=true eof=true file_lines=0\n",
                    spec.path, source.hash
                ));
            }
        } else {
            let ranges = line_ranges(&source.text);
            if spec.start_line == 0
                || spec.end_line < spec.start_line
                || spec.start_line > ranges.len().max(1)
            {
                return Err(format!(
                    "{}: invalid line range ({} lines)",
                    spec.path,
                    ranges.len()
                ));
            }
            let start = (spec.start_line - 1).min(ranges.len());
            let end = if a.view != View::Lines && spec.end_line == usize::MAX {
                (start + 1).min(ranges.len())
            } else {
                spec.end_line.min(ranges.len())
            };
            let mut prefix = String::new();
            if a.view != View::Lines {
                match crate::context::read_definition(
                    &mut resolver,
                    &spec.path,
                    &source.hash,
                    &source.text,
                    start,
                    end,
                    a.view,
                    a.max_bytes,
                ) {
                    Ok(unit) => {
                        units.push(unit);
                        continue;
                    }
                    Err(metadata) => prefix = metadata,
                }
            }
            // Page exact complete lines in bounded windows, instead of silently cutting a file.
            let mut at = start;
            while at < end {
                let mut next = at;
                while next < end
                    && ranges[next].1 - ranges[at].0
                        + spec.path.len()
                        + READ_HEADER_BYTES
                        + prefix.len()
                        <= a.max_bytes
                {
                    next += 1;
                }
                if next == at {
                    return Err(format!(
                        "{}:{} exceeds line budget; use raw=true",
                        spec.path,
                        at + 1
                    ));
                }
                units.push(format!(
                    "{prefix}{}",
                    window(&spec.path, &source.hash, &source.text, &ranges, at, next,)
                ));
                at = next;
            }
            if start == end {
                units.push(format!(
                    "{prefix}{}",
                    window(&spec.path, &source.hash, &source.text, &ranges, start, end,)
                ));
            }
        }
    }
    let revision = digest(revision.as_bytes());
    page(
        &units,
        &[],
        a.cursor.as_deref(),
        usize::MAX,
        a.max_bytes,
        &key,
        &revision,
        json!({"mode":"exact UTF-8 source; raw byte ranges exclude headers"}),
    )
}

pub fn apply(workspace: &Workspace, args: Value) -> Result<Value> {
    let a: Apply = parse(args)?;
    if a.files.is_empty() || a.files.len() > 16 {
        return Err("files must contain 1..16 entries".into());
    }
    let mut names = BTreeSet::new();
    let mut identities = BTreeSet::new();
    let mut plans = Vec::new();
    if a.preview_bytes > 16384 {
        return Err("preview_bytes must be 0..16384; no writes".into());
    }
    let mut preview = String::new();
    let mut preview_shown = 0;
    let mut preview_omitted = 0;
    let mut receipts = Vec::new();
    let mut replacement_count = 0;
    let mut changed_replacement_count = 0;
    let mut removed_bytes = 0;
    let mut inserted_bytes = 0;
    for mut f in a.files {
        f.path = workspace.normalize(&f.path, false)?;
        if !names.insert(f.path.clone()) {
            return Err("duplicate file path".into());
        }
        let source = workspace.read(&f.path)?;
        if !identities.insert(source.identity) {
            return Err("hard-linked aliases in one edit batch rejected".into());
        }
        if source.hash != f.expected_sha256 {
            return Err(format!("{}: stale expected_sha256; no writes", f.path));
        }
        if f.replacements.is_empty() || f.replacements.len() > 64 {
            return Err("replacements must contain 1..64 entries".into());
        }
        let mut edits = Vec::new();
        for r in f.replacements {
            if r.old.is_empty() {
                return Err("old must be nonempty; use native edit for empty/new files".into());
            }
            let mut hits = Vec::new();
            let mut search = 0;
            while let Some(found) = source.text[search..].find(&r.old) {
                let at = search + found;
                hits.push(at);
                search = at + source.text[at..].chars().next().unwrap().len_utf8();
                if hits.len() > 1 {
                    break;
                }
            }
            if hits.len() != 1 {
                return Err(format!(
                    "{}: old text must occur exactly once ({} occurrences); no writes",
                    f.path,
                    hits.len()
                ));
            }
            edits.push((hits[0], hits[0] + r.old.len(), r.new));
        }
        edits.sort_by_key(|e| e.0);
        if edits.windows(2).any(|p| p[0].1 > p[1].0) {
            return Err("overlapping replacements; no writes".into());
        }
        if source.links > 1 {
            return Err(format!(
                "{}: editing hard-linked files is unsupported; no writes",
                f.path
            ));
        }
        let mut output = source.text.clone();
        for (start, end, new) in edits.iter().rev() {
            output.replace_range(*start..*end, new);
        }
        if output.len() as u64 > crate::workspace::MAX_FILE || output.contains('\0') {
            return Err("new content exceeds file limit or contains NUL".into());
        }
        let hash = digest(output.as_bytes());
        let file_changed = output != source.text;
        let mut current_ranges = Vec::new();
        let mut displacement = 0isize;
        let mut file_removed = 0;
        let mut file_inserted = 0;
        for (start, end, new) in &edits {
            let at = (*start as isize + displacement) as usize;
            if source.text[*start..*end] != *new {
                current_ranges.push((at, at + new.len()));
                file_removed += end - start;
                file_inserted += new.len();
            }
            displacement += new.len() as isize - (*end - *start) as isize;
        }
        // Distinct replacements can cancel out into an identical final file.
        if !file_changed {
            current_ranges.clear();
            file_removed = 0;
            file_inserted = 0;
        }
        replacement_count += edits.len();
        changed_replacement_count += current_ranges.len();
        removed_bytes += file_removed;
        inserted_bytes += file_inserted;
        receipts.push(json!({"path":f.path,"sha256":hash,"bytes":output.len(),"changed":file_changed,
            "replacements":edits.len(),"changed_replacements":current_ranges.len(),
            "removed_bytes":file_removed,"inserted_bytes":file_inserted,"current_byte_ranges":current_ranges}));
        if a.preview_bytes > 0 && !current_ranges.is_empty() {
            let lines = line_ranges(&output);
            let mut spans: Vec<(usize, usize)> = Vec::new();
            for (start, end) in &current_ranges {
                let line = output[..*start].bytes().filter(|b| *b == b'\n').count();
                let last = output[..*end].bytes().filter(|b| *b == b'\n').count();
                let from = line.saturating_sub(2).min(lines.len());
                let to = (last + 3).min(lines.len());
                if let Some(previous) = spans.last_mut() {
                    if from <= previous.1 {
                        previous.1 = previous.1.max(to);
                        continue;
                    }
                }
                spans.push((from, to));
            }
            for (from, to) in spans {
                let block = window(&f.path, &hash, &output, &lines, from, to);
                if preview.len() + block.len() <= a.preview_bytes {
                    preview.push_str(&block);
                    preview_shown += 1;
                } else {
                    preview_omitted += 1;
                }
            }
        }
        plans.push((
            f.path,
            source.hash,
            source.identity,
            source.mode,
            output,
            file_changed,
        ));
    }
    let changed_files = plans.iter().filter(|p| p.5).count();
    let mut receipt = json!({"text":preview,"status":if changed_files>0 {"applied"} else {"unchanged"},"files":receipts,
        "counts":{"files":plans.len(),"changed_files":changed_files,"replacements":replacement_count,
            "changed_replacements":changed_replacement_count,"removed_bytes":removed_bytes,"inserted_bytes":inserted_bytes},
        "atomicity":"per-file atomic rename; batch validated before writes; external writers must be quiescent; no multi-file crash transaction"});
    if a.preview_bytes > 0 {
        receipt["preview"] = json!({"budget_bytes":a.preview_bytes,"shown_windows":preview_shown,"omitted_windows":preview_omitted,"complete":preview_omitted==0});
    }
    // Compute and bound the entire model-visible receipt before any publication.
    if super::display_result(&receipt).len() > 65536 {
        return Err("edit receipt exceeds 64KiB; split edit batch; no writes".into());
    }
    let mut staged = Vec::new();
    for (i, (path, _, _, mode, text, changed)) in plans.iter().enumerate() {
        if *changed {
            staged.push((i, workspace.stage(path, text.as_bytes(), *mode, i)?));
        }
    }
    // Revalidate ALL expectations after staging and before the first publication.
    for (path, hash, identity, _, _, _) in &plans {
        let current = workspace.read(path)?;
        if &current.hash != hash || &current.identity != identity {
            return Err(format!("{path}: changed before publication; no writes"));
        }
    }
    let mut published = Vec::new();
    for (i, stage) in &mut staged {
        if let Err(e) = stage.publish() {
            return Err(format!("publication failed: {e}; files that may already be changed: {:?}; current file: {}; reread before retry. Multi-file publication is not atomic",published,plans[*i].0));
        }
        published.push(plans[*i].0.clone());
    }
    Ok(receipt)
}

#[path = "compact_read.rs"]
mod compact_read;
pub fn read_compact(workspace: &Workspace, args: Value) -> Result<Value> {
    compact_read::run(workspace, args)
}
