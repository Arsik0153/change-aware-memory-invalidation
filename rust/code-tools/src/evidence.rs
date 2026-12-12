//! Self-contained pages. IDs never authorize omission from a later request/page.
use crate::workspace::Result;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
#[derive(Clone, Debug)]
pub struct Block {
    pub path: String,
    pub hash: String,
    pub start: usize,
    pub end: usize,
    pub first_line: usize,
    pub last_line: usize,
    pub file_lines: usize,
    pub whole_file: bool,
    pub eof: bool,
    pub label: String,
    pub definition: bool,
    pub source: String,
    pub omitted: Option<&'static str>,
}
#[derive(Clone, Debug, Default)]
pub struct Unit {
    pub label: String,
    pub blocks: Vec<Block>,
}
#[path = "fast_evidence.rs"]
mod fast_evidence;
type Files = BTreeSet<(String, String)>;
type Seen = Vec<(String, String, usize, usize, String)>;
fn files(units: &[&Unit]) -> Files {
    units
        .iter()
        .flat_map(|u| u.blocks.iter().map(|b| (b.path.clone(), b.hash.clone())))
        .collect()
}
fn table(files: &Files) -> (String, BTreeMap<(String, String), String>) {
    let mut text = String::new();
    let mut ids = BTreeMap::new();
    for (i, (path, hash)) in files.iter().enumerate() {
        let id = format!("F{i}");
        text.push_str(&format!("{id} path={} sha256={hash}\n", json!(path)));
        ids.insert((path.clone(), hash.clone()), id);
    }
    (text, ids)
}
fn body(units: &[&Unit], ids: &BTreeMap<(String, String), String>) -> Result<String> {
    body_format(units, ids, false)
}
fn body_format(
    units: &[&Unit],
    ids: &BTreeMap<(String, String), String>,
    fast: bool,
) -> Result<String> {
    if fast {
        return fast_evidence::render(units, ids);
    }
    let mut output = String::new();
    let mut seen: Seen = Vec::new();
    let mut block_id = 0;
    for unit in units {
        let mut text = unit.label.clone();
        for block in &unit.blocks {
            let id = format!("B{block_id}");
            block_id += 1;
            let file = &ids[&(block.path.clone(), block.hash.clone())];
            let retained = seen.iter().find(|(path, hash, start, end, _)| {
                path == &block.path
                    && hash == &block.hash
                    && *start <= block.start
                    && *end >= block.end
            });
            let key = if block.definition {
                "definition_complete"
            } else {
                "source_complete"
            };
            let prefix = format!(
                "{id} {file} {} bytes={}..{} lines={}..{}",
                block.label, block.start, block.end, block.first_line, block.last_line
            );
            let retained_id = retained.map(|b| b.4.clone());
            let shown = block.omitted.is_none() && retained_id.is_none();
            let complete = shown || retained_id.is_some();
            text.push_str(&format!(
                "{prefix} {key}={complete} complete_file={} eof={} file_lines={} body_bytes={}{}\n",
                complete && block.whole_file,
                complete && block.eof,
                block.file_lines,
                if shown { block.source.len() } else { 0 },
                if let Some(prior) = retained_id {
                    format!(" source_in={prior}")
                } else if !shown {
                    format!(
                        " source_omitted=true reason={}",
                        if block.omitted.is_some() {
                            "related_budget"
                        } else {
                            "context_budget"
                        }
                    )
                } else {
                    String::new()
                }
            ));
            if shown {
                text.push_str(&block.source);
                if !block.source.ends_with('\n') {
                    text.push('\n');
                }
                seen.push((
                    block.path.clone(),
                    block.hash.clone(),
                    block.start,
                    block.end,
                    id,
                ));
            }
        }
        output.push_str(&text);
    }
    Ok(output)
}
/// Charge a conservative full standalone rendering, including file hashes and IDs.
fn clipped(unit: Unit, budget: usize, padding: usize) -> Option<(Unit, usize)> {
    clipped_format(unit, budget, padding, false)
}
fn clipped_format(
    mut unit: Unit,
    budget: usize,
    padding: usize,
    fast: bool,
) -> Option<(Unit, usize)> {
    loop {
        let (header, ids) = table(&files(&[&unit]));
        let size = header.len() + body_format(&[&unit], &ids, fast).ok()?.len() + padding;
        if size <= budget {
            return Some((unit, size));
        }
        let index = if padding > 0 {
            unit.blocks
                .iter()
                .enumerate()
                .filter(|(_, b)| b.omitted.is_none() && !b.source.is_empty())
                .max_by_key(|(_, b)| (b.definition, b.source.len()))
                .map(|(i, _)| i)
        } else {
            unit.blocks
                .iter()
                .rposition(|b| b.omitted.is_none() && !b.source.is_empty())
        }?;
        unit.blocks[index].omitted = Some("budget");
    }
}
pub fn secondary(unit: Unit, budget: usize) -> Option<(Unit, usize)> {
    clipped(unit, budget, 64)
}
pub fn secondary_fast(unit: Unit, budget: usize) -> Option<(Unit, usize)> {
    clipped_format(unit, budget, 64, true)
}
pub fn full_size(unit: &Unit) -> usize {
    let (header, ids) = table(&files(&[unit]));
    header.len() + body(&[unit], &ids).unwrap().len()
}
fn revision(units: &[Unit], readset: &str) -> String {
    let mut hash = Sha256::new();
    hash.update(readset.as_bytes());
    for unit in units {
        hash.update((unit.label.len() as u64).to_le_bytes());
        hash.update(unit.label.as_bytes());
        for block in &unit.blocks {
            // Fixed fields plus exact source bind parse/fallback and selection changes.
            let mut metadata = block.clone();
            metadata.source.clear();
            let text = format!("{metadata:?}");
            hash.update((text.len() as u64).to_le_bytes());
            hash.update(text.as_bytes());
            hash.update((block.source.len() as u64).to_le_bytes());
            hash.update(block.source.as_bytes());
        }
    }
    format!("{:x}", hash.finalize())
}
pub fn page(
    units: &[Unit],
    cursor: Option<&str>,
    max_bytes: usize,
    key: &str,
    readset: &str,
) -> Result<Value> {
    page_format(units, cursor, max_bytes, key, readset, false, None)
}
pub fn page_fast(
    units: &[Unit],
    cursor: Option<&str>,
    max_bytes: usize,
    key: &str,
    readset: &str,
) -> Result<Value> {
    page_format(units, cursor, max_bytes, key, readset, true, None)
}
pub fn page_intent(
    units: &[Unit],
    cursor: Option<&str>,
    max_bytes: usize,
    key: &str,
    readset: &str,
    first_page_end: Option<usize>,
) -> Result<Value> {
    let identity = format!("{readset}:{first_page_end:?}");
    page_format(
        units,
        cursor,
        max_bytes,
        key,
        &identity,
        true,
        first_page_end,
    )
}

pub fn fits_fast(units: &[&Unit], max_bytes: usize) -> bool {
    if units
        .iter()
        .flat_map(|u| &u.blocks)
        .any(|b| b.omitted.is_some())
    {
        return false;
    }
    let (header, ids) = table(&files(units));
    fast_evidence::render(units, &ids).is_ok_and(|text| header.len() + text.len() <= max_bytes)
}

pub fn full_size_fast(unit: &Unit) -> usize {
    let (header, ids) = table(&files(&[unit]));
    header.len() + body_format(&[unit], &ids, true).unwrap().len()
}
fn page_format(
    units: &[Unit],
    cursor: Option<&str>,
    max_bytes: usize,
    key: &str,
    readset: &str,
    fast: bool,
    first_page_end: Option<usize>,
) -> Result<Value> {
    let bounded: Vec<_> = units
        .iter()
        .map(|u| {
            clipped_format(u.clone(), max_bytes, 0, fast)
                .map(|p| p.0)
                .ok_or_else(|| {
                    "evidence metadata exceeds max_bytes; increase budget or narrow names/paths"
                        .to_owned()
                })
        })
        .collect::<Result<_>>()?;
    let units = &bounded;
    let revision = revision(units, readset);
    let cursor_for = |position: usize| {
        if fast {
            // Bind the position too, so skipping units by editing a cursor fails.
            let checksum =
                crate::workspace::digest(format!("{key}:{revision}:{position}").as_bytes());
            format!("{checksum}:{position}")
        } else {
            format!("{key}:{revision}:{position}")
        }
    };
    let offset = if let Some(cursor) = cursor {
        if fast {
            let position = cursor
                .rsplit_once(':')
                .and_then(|(_, n)| n.parse::<usize>().ok())
                .ok_or("invalid cursor")?;
            if cursor != cursor_for(position) {
                return Err("stale or mismatched cursor; restart without cursor".into());
            }
            position
        } else {
            let fields: Vec<_> = cursor.split(':').collect();
            if fields.len() != 3 || fields[0] != key || fields[1] != revision {
                return Err("stale or mismatched cursor; restart without cursor".into());
            }
            fields[2].parse::<usize>().map_err(|_| "invalid cursor")?
        }
    } else {
        0
    };
    if offset > units.len() {
        return Err("cursor outside results".into());
    }
    let mut selected = Vec::new();
    let mut end = offset;
    let mut text = String::new();
    let limit = if offset == 0 {
        first_page_end.unwrap_or(units.len())
    } else {
        units.len()
    };
    while end < limit {
        // Long fast listings contain labels only. No path table or body
        // depends on later entries in such a page.
        if fast && units[end].blocks.is_empty() {
            if text.len() + units[end].label.len() > max_bytes {
                break;
            }
            text.push_str(&units[end].label);
            selected.push(&units[end]);
            end += 1;
            continue;
        }
        let mut next = selected.clone();
        next.push(&units[end]);
        let (header, ids) = table(&files(&next));
        let content = body_format(&next, &ids, fast)?;
        if header.len() + content.len() > max_bytes {
            break;
        }
        selected = next;
        text = header + &content;
        end += 1;
    }
    if end == offset && end < units.len() {
        return Err("one evidence result exceeds max_bytes; increase budget".into());
    }
    Ok(
        json!({"text":text,"returned":end-offset,"total":units.len(),"continuation":if end<units.len(){Some(cursor_for(end))}else{None},"details":{"deferred_results":units.len()-end}}),
    )
}
