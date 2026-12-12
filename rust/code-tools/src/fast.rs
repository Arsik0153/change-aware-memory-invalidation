//! Opt-in acquisition-only catalog: one bounded, current-source evidence plan.
use crate::{
    evidence::{self, Block, Unit},
    workspace::{digest, Result, Workspace},
};
use ignore::WalkBuilder;
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};

const READ_BYTES: usize = 16 * 1024 * 1024;
const SCAN_BYTES: usize = 64 * 1024 * 1024;
const RULE: &str = "fast-get/3";
#[path = "fast_intent.rs"]
mod intent;
fn budget() -> usize {
    16000
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Args {
    intent: Option<String>,
    #[serde(default)]
    names: Vec<String>,
    #[serde(default)]
    files: Vec<Value>,
    #[serde(default)]
    paths: Vec<String>,
    #[serde(default = "budget")]
    max_bytes: usize,
    cursor: Option<String>,
}
#[derive(Default)]
struct Observed(BTreeMap<String, Option<String>>);
impl Observed {
    fn add(&mut self, path: String, hash: Option<String>) -> Result<()> {
        if let Some(first) = self.0.get(&path) {
            if first != &hash {
                return Err("source changed between acquisition selectors; retry".into());
            }
        } else {
            self.0.insert(path, hash);
        }
        Ok(())
    }
    fn extend(&mut self, observations: BTreeMap<String, Option<String>>) -> Result<()> {
        for (path, hash) in observations {
            self.add(path, hash)?;
        }
        Ok(())
    }
    fn validate(&self, workspace: &Workspace) -> Result<()> {
        for (path, hash) in &self.0 {
            if workspace.read_optional(path)?.map(|s| s.hash) != *hash {
                return Err("source changed while acquiring evidence; retry".into());
            }
        }
        Ok(())
    }
}
fn block(
    path: &str,
    hash: &str,
    text: &str,
    lines: &[(usize, usize)],
    start: usize,
    end: usize,
) -> Block {
    let first = lines[start].0;
    let last = lines[end - 1].1;
    Block {
        path: path.into(),
        hash: hash.into(),
        start: first,
        end: last,
        first_line: start + 1,
        last_line: end,
        file_lines: lines.len(),
        whole_file: first == 0 && last == text.len(),
        eof: last == text.len(),
        label: "source".into(),
        definition: false,
        source: text[first..last].into(),
        omitted: None,
    }
}
fn discover(workspace: &Workspace, paths: &[String]) -> Result<Vec<String>> {
    let mut files = Vec::new();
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
        let path = entry
            .path()
            .strip_prefix(&workspace.root)
            .map_err(|e| e.to_string())?
            .to_str()
            .ok_or("non UTF-8 filename")?
            .to_owned();
        if !paths.is_empty()
            && !paths
                .iter()
                .any(|p| p.is_empty() || path == *p || Path::new(&path).starts_with(p))
        {
            continue;
        }
        files.push(path);
        if files.len() > 20000 {
            return Err("search exceeds 20000 files; restrict paths".into());
        }
    }
    files.sort();
    workspace.check_root()?;
    Ok(files)
}
// JSON quotes delimiters and backslashes. Keep ordinary records for control
// characters, extra line separators and bidirectional formatting controls.
fn navigation_path(path: &str) -> bool {
    !path.chars().any(|c| {
        c.is_control()
            || matches!(
                c,
                '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}'
            )
    })
}

// Only group consecutive siblings when the entire listing will fit. Each
// JSON object is independent, including the trailing slash of its prefix.
fn grouped_listing(files: &[String], plain: &[Unit], max_bytes: usize) -> Option<String> {
    fn directory(path: &str) -> &str {
        &path[..path.rfind('/').map_or(0, |i| i + 1)]
    }
    // Even grouped names need their basename, quotes and a separator.
    // Stop before serializing a large directory that cannot fit.
    let mut remaining = max_bytes;
    for path in files {
        remaining = remaining.checked_sub(path.len() - directory(path).len() + 3)?;
    }
    let mut output = String::new();
    let mut start = 0;
    let mut original = 0;
    while start < files.len() {
        let prefix = directory(&files[start]);
        let mut end = start + 1;
        while end < files.len() && directory(&files[end]) == prefix {
            end += 1;
        }
        let size: usize = plain[start..end].iter().map(|u| u.label.len()).sum();
        original += size;
        let group = &files[start..end];
        let row =
            (group.len() > 1 && !prefix.is_empty() && group.iter().all(|p| navigation_path(p)))
                .then(|| {
                    let names: Vec<_> = group.iter().map(|p| &p[prefix.len()..]).collect();
                    format!("{}\n", json!({"prefix":prefix,"names":names}))
                });
        if let Some(row) = row.filter(|s| s.len() < size) {
            output.push_str(&row);
        } else {
            if output.len() + size > max_bytes {
                return None;
            }
            for unit in &plain[start..end] {
                output.push_str(&unit.label);
            }
        }
        if output.len() > max_bytes {
            return None;
        }
        start = end;
    }
    // Keep the familiar flat form unless grouping saves at least a quarter.
    (original > 0 && output.len() * 4 <= original * 3).then_some(output)
}
fn listing(
    workspace: &Workspace,
    paths: &[String],
    max_bytes: usize,
    cursor: Option<&str>,
    key_args: &Value,
) -> Result<Value> {
    let files = discover(workspace, paths)?;
    let mut units: Vec<_> = files
        .iter()
        .map(|path| Unit {
            label: format!("path={}\n", json!(path)),
            blocks: Vec::new(),
        })
        .collect();
    let grouped = grouped_listing(&files, &units, max_bytes);
    let grouped_counts = grouped.is_some();
    if let Some(label) = grouped {
        units = vec![Unit {
            label,
            blocks: Vec::new(),
        }];
    } else if units.is_empty() {
        units.push(Unit {
            label: "listing status=empty\n".into(),
            blocks: Vec::new(),
        });
    }
    let key =
        digest(format!("{}:{RULE}:listing/2:{key_args}", env!("CARGO_PKG_VERSION")).as_bytes());
    let identity = digest(format!("{paths:?}:{files:?}").as_bytes());
    let mut result = evidence::page_fast(&units, cursor, max_bytes, &key, &identity)?;
    if grouped_counts {
        result["returned"] = json!(files.len());
        result["total"] = json!(files.len());
    }
    result["get"] = json!({"listing":{"files":files.len(),"paths":"workspace_relative","ignore":"gitignore+.ignore; hidden/symlinks excluded","source_read":false}});
    Ok(result)
}
pub fn run(workspace: &Workspace, args: Value) -> Result<Value> {
    run_with_limits(workspace, args, READ_BYTES, SCAN_BYTES)
}
pub(crate) fn run_with_limits(
    workspace: &Workspace,
    args: Value,
    read_limit: usize,
    scan_limit: usize,
) -> Result<Value> {
    let read_limit = read_limit.min(READ_BYTES);
    let scan_limit = scan_limit.min(SCAN_BYTES);
    let mut key_args = args.clone();
    key_args
        .as_object_mut()
        .ok_or("arguments must be object")?
        .remove("cursor");
    let a: Args = serde_json::from_value(args).map_err(|e| e.to_string())?;
    if !(512..=131072).contains(&a.max_bytes) {
        return Err("max_bytes must be 512..131072".into());
    }
    if a.intent.is_none() && a.names.is_empty() && a.files.is_empty() && a.paths.is_empty() {
        return Err("provide intent, paths, names or files".into());
    }
    if a.names.len() > 8 || a.files.len() > 32 {
        return Err("names <=8 and files <=32 required".into());
    }
    if a.paths.len() > 32 {
        return Err("paths must contain at most 32 scopes".into());
    }
    let paths = a
        .paths
        .iter()
        .map(|p| workspace.normalize(p, true))
        .collect::<Result<BTreeSet<_>>>()?
        .into_iter()
        .collect::<Vec<_>>();
    for path in &paths {
        workspace.check_search_path(path)?;
    }
    workspace.check_root()?;
    if let Some(description) = &a.intent {
        if !a.names.is_empty() || !a.files.is_empty() {
            return Err("intent is exclusive with names and files".into());
        }
        if description.trim().is_empty() || description.chars().count() > 4096 {
            return Err("intent must contain 1..4096 Unicode characters".into());
        }
        return intent::run(
            workspace,
            description,
            &paths,
            a.max_bytes,
            a.cursor.as_deref(),
            &key_args,
            read_limit,
            scan_limit,
        );
    }
    if a.names.is_empty() && a.files.is_empty() {
        return listing(
            workspace,
            &paths,
            a.max_bytes,
            a.cursor.as_deref(),
            &key_args,
        );
    }
    let mut observed = Observed::default();
    let mut identities = Vec::new();
    let mut primary = Vec::new();
    let mut tails = Vec::new();
    let reference_allowance = 2048usize.min(a.max_bytes / 6);
    let mut notices = Vec::new();
    let mut related = Vec::new();
    let mut audit = serde_json::Map::new();
    let mut read_bytes = 0;
    let mut scanned = 0;
    let mut file_owners = BTreeMap::new();
    let mut missing = BTreeSet::new();
    let mut direct_seen = BTreeSet::new();
    if !a.files.is_empty() {
        let direct = crate::tools::compact_read::collect_bounded(
            workspace,
            json!({"files":a.files,"max_bytes":a.max_bytes}),
            32 * 1024 * 1024,
        )?;
        read_bytes += direct.read_bytes;
        if read_bytes > read_limit {
            return Err("explicit read exceeds source budget; narrow files".into());
        }
        missing = direct.missing_requests;
        observed.extend(direct.observed)?;
        identities.push(direct.identity);
        for (mut unit, index) in direct.units.into_iter().zip(direct.owners) {
            let spec = &a.files[index];
            let target = spec.get("start_line").and_then(Value::as_u64).unwrap_or(1) != 1
                || spec.get("end_line").is_some();
            let is_missing = missing.contains(&index);
            if !is_missing {
                unit.label = format!("file={index}\n");
            }
            file_owners.insert(unit.label.clone(), index);
            if is_missing {
                notices.push(unit);
            } else if target {
                if direct_seen.insert(index) {
                    primary.push(unit);
                } else {
                    tails.push(unit);
                }
            } else {
                tails.push(unit);
            }
        }
    }
    if !a.names.is_empty() {
        let named = crate::named_context::collect_with_related_limit(
            workspace,
            &a.names,
            &paths,
            a.max_bytes,
            read_limit.saturating_sub(read_bytes),
            scan_limit.saturating_sub(scanned),
            reference_allowance,
        )?;
        read_bytes += named.read_bytes;
        scanned += named.scan_bytes;
        observed.extend(named.observed)?;
        identities.push(named.identity);
        for seed in named.seeds {
            if seed.blocks.iter().any(|b| b.definition) {
                primary.push(seed);
            } else {
                notices.push(seed);
            }
        }
        related.extend(named.related);
        audit.insert("names".into(), named.context["statuses"].clone());
        let source = &named.context["relations"];
        let mut relations = json!({"found":source["found"],"deferred":source["deferred"],"clipped":source["source_blocks_clipped"],"scan_complete":source["candidate_scan_complete"],"exhaustive":false});
        if source["unresolved"]
            .as_object()
            .map(|m| !m.is_empty())
            .unwrap_or(false)
        {
            relations["unresolved"] = source["unresolved"].clone();
        }
        audit.insert("relations".into(), relations);
    }
    if read_bytes > read_limit || scanned > scan_limit {
        return Err("acquisition exceeded its shared source/scan budget".into());
    }
    primary.sort_by_key(evidence::full_size_fast);
    let mut units = primary;
    units.extend(notices);
    units.extend(related);
    units.extend(tails);
    if units
        .iter()
        .flat_map(|u| &u.blocks)
        .map(|b| b.source.len())
        .sum::<usize>()
        > 32 * 1024 * 1024
    {
        return Err("rendered acquisition exceeds 32 MiB; narrow selectors".into());
    }
    observed.validate(workspace)?;
    let key = digest(
        format!(
            "{}:{RULE}:{read_limit}:{scan_limit}:{key_args}",
            env!("CARGO_PKG_VERSION")
        )
        .as_bytes(),
    );
    let revision = digest(format!("{identities:?}:{:?}:{audit:?}", observed.0).as_bytes());
    let mut result =
        evidence::page_fast(&units, a.cursor.as_deref(), a.max_bytes, &key, &revision)?;
    if !a.files.is_empty() {
        let end = units.len()
            - result["details"]["deferred_results"]
                .as_u64()
                .ok_or("invalid internal page counts")? as usize;
        let deferred: BTreeSet<_> = units[end..]
            .iter()
            .filter_map(|u| file_owners.get(&u.label).copied())
            .collect();
        if !missing.is_empty() || !deferred.is_empty() {
            audit.insert("files".into(),json!({"missing":missing.len(),"deferred_missing":deferred.intersection(&missing).count(),"deferred":deferred}));
        }
    }
    if !audit.is_empty() {
        result["get"] = Value::Object(audit);
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn first_observation_cannot_be_replaced_by_another_selector() {
        let mut observed = Observed::default();
        observed.add("a".into(), Some("first".into())).unwrap();
        assert!(observed.add("a".into(), Some("other".into())).is_err());
        assert!(observed.add("a".into(), None).is_err());
        let mut missing = Observed::default();
        missing.add("a".into(), None).unwrap();
        assert!(missing.add("a".into(), Some("first".into())).is_err());
    }
}

#[cfg(test)]
mod quota_tests {
    use super::*;
    #[test]
    fn skipped_binary_bodies_consume_descriptor_scan_budget() {
        let d = tempfile::tempdir().unwrap();
        std::fs::write(d.path().join("a.bin"), [0u8; 16]).unwrap();
        std::fs::write(d.path().join("b.bin"), [0u8; 16]).unwrap();
        let w = Workspace::new(d.path()).unwrap();
        let page = run_with_limits(&w, json!({"intent":"describe content"}), 4096, 24).unwrap();
        let audit = &page["get"]["intent"];
        assert_eq!(audit["skipped"]["counts"]["binary"], 1);
        assert_eq!(audit["reason"], "scan_budget");
        assert_eq!(audit["scan_complete"], false);
        assert_eq!(audit["status"], "unresolved");
    }
    #[test]
    fn duplicate_direct_requests_stop_at_incremental_quotas() {
        let d = tempfile::tempdir().unwrap();
        std::fs::write(d.path().join("a.txt"), "blank line\n".repeat(17)).unwrap();
        let w = Workspace::new(d.path()).unwrap();
        let err = crate::tools::compact_read::collect_bounded(
            &w,
            json!({"files":[{"path":"a.txt"},{"path":"a.txt"}],"max_bytes":512}),
            600,
        )
        .err()
        .unwrap();
        assert!(err.contains("rendering exceeds"), "{err}");
    }
    #[test]
    fn strict_name_scan_charges_skipped_bodies_without_changing_legacy_defaults() {
        let d = tempfile::tempdir().unwrap();
        std::fs::write(d.path().join("a.py"), [0u8; 16]).unwrap();
        std::fs::write(d.path().join("b.py"), [0u8; 16]).unwrap();
        let w = Workspace::new(d.path()).unwrap();
        let named =
            crate::named_context::collect_with_limits(&w, &["missing".into()], &[], 512, 1024, 24)
                .unwrap();
        assert!(named.seeds[0].label.contains("status=deferred"));
    }
}
