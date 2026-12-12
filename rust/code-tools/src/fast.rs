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
const MAX_WINDOWS: usize = 20000;
const CONTEXT_LINES: usize = 2;
const RULE: &str = "fast-get/2-declarations";
#[path = "fast_declarations.rs"]
mod declarations;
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
    queries: Vec<String>,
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
struct Literal {
    units: Vec<Unit>,
    coverage: Vec<BTreeSet<usize>>,
    seeds: Vec<crate::named_context::PhysicalSeed>,
    observed: BTreeMap<String, Option<String>>,
    identity: String,
    retained: usize,
    scanned: usize,
    audit: Value,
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
        omitted: false,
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
fn literals(
    workspace: &Workspace,
    args: &Args,
    paths: &[String],
    scan_limit: usize,
    source_limit: usize,
    window_limit: usize,
) -> Result<Literal> {
    let files = discover(workspace, paths)?;
    let mut units = Vec::new();
    let mut observed = BTreeMap::new();
    let mut coverage = Vec::new();
    let mut declaration_plan = declarations::Declarations::default();
    let mut parser = crate::syntax::Resolver::default();
    let mut remaining = scan_limit;
    let mut retained = 0;
    let mut matches = vec![0usize; args.queries.len()];
    let mut complete = true;
    let mut reason = None;
    let mut skipped = Vec::new();
    'files: for path in &files {
        let source = match workspace.read_budgeted(path, &mut remaining) {
            Ok(source) => source,
            Err(error) => {
                let content = error.strip_prefix(&format!("{path}: ")).unwrap_or("");
                if content == "scan byte budget exhausted" {
                    complete = false;
                    reason = Some("scan_budget");
                    break;
                }
                if content.starts_with("not UTF-8")
                    || content == "binary NUL content"
                    || content.starts_with("requires regular file <=")
                {
                    skipped.push(json!({"path":path,"reason":content}));
                    complete = false;
                    reason = Some("skipped_source");
                    continue;
                }
                return Err(error);
            }
        };
        observed.insert(path.clone(), Some(source.hash.clone()));
        let lines = crate::tools::line_ranges(&source.text);
        let mut spans: Vec<(usize, usize, BTreeSet<usize>)> = Vec::new();
        for (line, (start, end)) in lines.iter().enumerate() {
            let hit: BTreeSet<_> = args
                .queries
                .iter()
                .enumerate()
                .filter_map(|(i, query)| {
                    if source.text[*start..*end].contains(query) {
                        matches[i] += 1;
                        Some(i)
                    } else {
                        None
                    }
                })
                .collect();
            if hit.is_empty() {
                continue;
            }
            let start = line.saturating_sub(CONTEXT_LINES);
            let end = (line + 1 + CONTEXT_LINES).min(lines.len());
            if let Some(last) = spans.last_mut() {
                if start <= last.1 {
                    last.1 = last.1.max(end);
                    last.2.extend(hit);
                    continue;
                }
            }
            if spans.len() >= window_limit {
                return Err("search exceeds 20000 spans; restrict paths/queries".into());
            }
            spans.push((start, end, hit));
        }
        declaration_plan.file(path, &source, &lines, &spans, args, &mut parser);
        for (start, end, queries) in spans {
            let label = format!("queries={}\n", json!(queries));
            let mut at = start;
            while at < end {
                let mut next = at + 1;
                let mut item = Unit {
                    label: label.clone(),
                    blocks: vec![block(path, &source.hash, &source.text, &lines, at, next)],
                };
                if evidence::full_size_fast(&item) > args.max_bytes {
                    return Err(format!("{path}:{} exceeds search line budget; use files with raw=true or increase max_bytes",at+1));
                }
                while next < end
                    && lines[next].1 - lines[at].0
                        <= args
                            .max_bytes
                            .saturating_sub(path.len() + label.len() + 320)
                {
                    next += 1;
                }
                item.blocks[0] = block(path, &source.hash, &source.text, &lines, at, next);
                while evidence::full_size_fast(&item) > args.max_bytes && next > at + 1 {
                    next -= 1;
                    item.blocks[0] = block(path, &source.hash, &source.text, &lines, at, next);
                }
                let actual_queries: Vec<_> = args
                    .queries
                    .iter()
                    .enumerate()
                    .filter_map(|(i, q)| item.blocks[0].source.contains(q).then_some(i))
                    .collect();
                item.label = format!("queries={}\n", json!(actual_queries));
                if retained + item.blocks[0].source.len() > source_limit {
                    complete = false;
                    reason = Some("source_budget");
                    break 'files;
                }
                retained += item.blocks[0].source.len();
                coverage.push(actual_queries.into_iter().collect());
                units.push(item);
                if units.len() > window_limit {
                    return Err("search exceeds 20000 windows; restrict paths/queries".into());
                }
                at = next;
            }
        }
    }
    if units.is_empty() && !complete {
        coverage.push(BTreeSet::new());
        units.push(Unit {
            label: format!(
                "queries status=deferred reason={}\n",
                reason.unwrap_or("incomplete_scan")
            ),
            blocks: Vec::new(),
        });
    }
    // Zero matches is explicit, and never falsely exhaustive after a guard or skipped file.
    for (index, count) in matches.iter().enumerate() {
        if *count == 0 {
            coverage.push(BTreeSet::new());
            units.push(Unit {
                label: format!(
                    "query={index} text={} status={}\n",
                    json!(args.queries[index]),
                    if complete {
                        "no_match"
                    } else {
                        "unresolved_scan_incomplete"
                    }
                ),
                blocks: Vec::new(),
            });
        }
    }
    let selection = declaration_plan.select(
        args.queries.len(),
        args.max_bytes,
        source_limit.saturating_sub(retained),
    );
    let mut selected_units = selection.units;
    let mut selected_coverage = selection.coverage;
    selected_units.extend(units);
    selected_coverage.extend(coverage);
    selected_coverage.extend(selection.notices.iter().map(|_| BTreeSet::new()));
    selected_units.extend(selection.notices);
    let units = selected_units;
    let coverage = selected_coverage;
    retained += selection.retained;
    let skipped_count = skipped.len();
    let identity =
        digest(format!("{files:?}:{observed:?}:{skipped:?}:{complete}:{reason:?}").as_bytes());
    skipped.truncate(10);
    let mut audit = json!({"matched_lines":matches,"scan_complete":complete});
    if let Some(reason) = reason {
        audit["reason"] = json!(reason);
    }
    if selection.audit["parsed_files"].as_u64().unwrap_or(0) > 0
        || !selection.audit["fallbacks"].as_object().unwrap().is_empty()
    {
        audit["declarations"] = selection.audit;
    }
    if skipped_count > 0 {
        audit["skipped_count"] = json!(skipped_count);
        audit["skipped_first_10"] = json!(skipped);
    }
    Ok(Literal {
        units,
        coverage,
        seeds: selection.seeds,
        observed,
        identity,
        retained,
        scanned: scan_limit - remaining,
        audit,
    })
}
/// Front-load one result for each requested selector before alternatives/chunks.
struct Requested {
    unit: Unit,
    targets: BTreeSet<usize>,
    preferred: bool,
    cost: usize,
}
impl Requested {
    fn new(unit: Unit, targets: BTreeSet<usize>, preferred: bool) -> Self {
        let cost = evidence::full_size_fast(&unit);
        Self {
            unit,
            targets,
            preferred,
            cost,
        }
    }
}
fn fair_order(requests: Vec<Requested>) -> Vec<Unit> {
    let targets: BTreeSet<_> = requests
        .iter()
        .flat_map(|r| r.targets.iter().copied())
        .collect();
    let mut covered = BTreeSet::new();
    let mut selected = Vec::new();
    for target in targets {
        if covered.contains(&target) {
            continue;
        }
        if let Some((index, item)) = requests
            .iter()
            .enumerate()
            .filter(|(_, r)| r.targets.contains(&target))
            .min_by_key(|(i, r)| (!r.preferred, r.cost, *i))
        {
            covered.extend(item.targets.iter().copied());
            selected.push(index);
        }
    }
    selected.sort_by_key(|i| (requests[*i].cost, *i));
    let selected_set: BTreeSet<_> = selected.iter().copied().collect();
    selected.extend((0..requests.len()).filter(|i| !selected_set.contains(i)));
    let mut requests: Vec<_> = requests.into_iter().map(Some).collect();
    selected
        .into_iter()
        .map(|i| requests[i].take().unwrap().unit)
        .collect()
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
    if units.is_empty() {
        units.push(Unit {
            label: "listing status=empty\n".into(),
            blocks: Vec::new(),
        });
    }
    let key = digest(format!("{}:{RULE}:listing:{key_args}", env!("CARGO_PKG_VERSION")).as_bytes());
    let identity = digest(format!("{paths:?}:{files:?}").as_bytes());
    let mut result = evidence::page_fast(&units, cursor, max_bytes, &key, &identity)?;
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
    if a.intent.is_none()
        && a.names.is_empty()
        && a.queries.is_empty()
        && a.files.is_empty()
        && a.paths.is_empty()
    {
        return Err("provide names, queries or files".into());
    }
    if a.names.len() > 8 || a.queries.len() > 8 || a.files.len() > 32 {
        return Err("names/queries <=8 and files <=32 required".into());
    }
    if a.paths.len() > 32 {
        return Err("paths must contain at most 32 scopes".into());
    }
    for query in &a.queries {
        if query.is_empty() || query.len() > 512 || query.contains(['\n', '\r']) {
            return Err("queries must be nonempty single-line literals <=512 bytes".into());
        }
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
        if !a.names.is_empty() || !a.queries.is_empty() || !a.files.is_empty() {
            return Err("intent is exclusive with names, queries and files".into());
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
    if a.names.is_empty() && a.queries.is_empty() && a.files.is_empty() {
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
    let mut literal_units = Vec::new();
    let mut literal_seeds = Vec::new();
    let mut reference_allowance = 2048usize.min(a.max_bytes / 6);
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
                let preferred = direct_seen.insert(index);
                primary.push(Requested::new(
                    unit,
                    [index].into_iter().collect(),
                    preferred,
                ));
            } else {
                tails.push(unit);
            }
        }
    }
    // Literal acquisition gets its own opportunity before Python bare-name scanning.
    // An unresolved name therefore cannot monopolize either source delivery or scan work.
    if !a.queries.is_empty() {
        let scan_limit = if a.names.is_empty() {
            scan_limit
        } else {
            scan_limit / 2
        };
        let literal = literals(
            workspace,
            &a,
            &paths,
            scan_limit,
            read_limit.saturating_sub(read_bytes),
            MAX_WINDOWS,
        )?;
        read_bytes += literal.retained;
        scanned += literal.scanned;
        observed.extend(literal.observed)?;
        identities.push(literal.identity);
        literal_seeds = literal.seeds;
        literal_units = literal
            .units
            .into_iter()
            .zip(literal.coverage)
            .map(|(unit, queries)| {
                let preferred = unit.blocks.iter().any(|b| b.definition);
                Requested::new(
                    unit,
                    queries.into_iter().map(|q| 40 + q).collect(),
                    preferred,
                )
            })
            .collect();
        audit.insert("queries".into(), literal.audit);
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
        reference_allowance = reference_allowance.saturating_sub(
            named.context["relations"]["secondary_charged_bytes"]
                .as_u64()
                .unwrap_or(0) as usize,
        );
        observed.extend(named.observed)?;
        identities.push(named.identity);
        for (index, seed) in named.seeds.into_iter().enumerate() {
            if seed.blocks.iter().any(|b| b.definition) {
                primary.push(Requested::new(
                    seed,
                    [32 + index].into_iter().collect(),
                    true,
                ));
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
    if !literal_seeds.is_empty() {
        if reference_allowance >= 512 {
            let references = crate::named_context::related_from_physical(
                workspace,
                &paths,
                &literal_seeds,
                reference_allowance,
                read_limit.saturating_sub(read_bytes),
                scan_limit.saturating_sub(scanned),
            )?;
            read_bytes += references.read_bytes;
            scanned += references.scan_bytes;
            if references.audit["secondary_charged_bytes"]
                .as_u64()
                .unwrap_or(0)
                > reference_allowance as u64
            {
                return Err("related evidence exceeded its shared budget".into());
            }
            observed.extend(references.observed)?;
            identities.push(references.identity);
            related.extend(references.units);
            audit.insert("query_references".into(), references.audit);
        } else {
            audit.insert("query_references".into(),json!({"found":0,"seed_deferred":literal_seeds.len(),"reason":"related_budget","exhaustive":false}));
        }
    }
    primary.extend(literal_units);
    if read_bytes > read_limit || scanned > scan_limit {
        return Err("acquisition exceeded its shared source/scan budget".into());
    }
    let mut units = fair_order(primary);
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
            "{}:{RULE}:{read_limit}:{scan_limit}:{CONTEXT_LINES}:{key_args}",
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
    fn args() -> Args {
        serde_json::from_value(json!({"queries":["LEFT","RIGHT"],"max_bytes":512})).unwrap()
    }
    #[test]
    fn skipped_binary_bodies_consume_descriptor_scan_budget() {
        let d = tempfile::tempdir().unwrap();
        std::fs::write(d.path().join("a.bin"), [0u8; 16]).unwrap();
        std::fs::write(d.path().join("b.bin"), [0u8; 16]).unwrap();
        let w = Workspace::new(d.path()).unwrap();
        let plan = literals(&w, &args(), &[], 24, 4096, 10).unwrap();
        assert_eq!(plan.scanned, 16);
        assert_eq!(plan.audit["skipped_count"], 1);
        assert_eq!(plan.audit["reason"], "scan_budget");
        assert_eq!(plan.audit["scan_complete"], false);
        assert!(plan
            .units
            .iter()
            .any(|u| u.label.contains("status=deferred reason=scan_budget")));
    }
    #[test]
    fn spans_and_duplicate_direct_requests_stop_at_incremental_quotas() {
        let d = tempfile::tempdir().unwrap();
        std::fs::write(
            d.path().join("a.txt"),
            ("LEFT\n".to_owned() + &"blank\n".repeat(6)).repeat(4),
        )
        .unwrap();
        let w = Workspace::new(d.path()).unwrap();
        assert!(literals(&w, &args(), &[], 4096, 4096, 2)
            .err()
            .unwrap()
            .contains("spans"));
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
    fn zero_source_quota_and_split_query_provenance_are_explicit() {
        let d = tempfile::tempdir().unwrap();
        let text = format!(
            "LEFT {}\n{}RIGHT {}\n",
            "x".repeat(65),
            format!("{}\n", "x".repeat(70)).repeat(3),
            "x".repeat(65)
        );
        std::fs::write(d.path().join("a.txt"), &text).unwrap();
        let w = Workspace::new(d.path()).unwrap();
        let empty = literals(&w, &args(), &[], 4096, 0, 20).unwrap();
        assert_eq!(empty.retained, 0);
        assert_eq!(empty.audit["reason"], "source_budget");
        assert!(empty
            .units
            .iter()
            .any(|u| u.label.contains("status=deferred reason=source_budget")));
        let split = literals(&w, &args(), &[], 4096, 4096, 20).unwrap();
        assert!(split.units.len() > 1);
        for unit in split.units {
            let ids: Vec<usize> =
                serde_json::from_str(unit.label.trim().strip_prefix("queries=").unwrap()).unwrap();
            for i in ids {
                assert!(unit.blocks[0].source.contains(&args().queries[i]));
            }
        }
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
