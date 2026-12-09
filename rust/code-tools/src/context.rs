//! Bounded display selection. Syntax adapters supply spans; this layer never executes code.
use crate::{
    syntax::{Definition, Resolution, Resolver},
    tools::{line_ranges, window, FIND_HEADER_BYTES, SMALL_FILE_BYTES},
    workspace::Result,
};
use regex::Regex;
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum View {
    Auto,
    Lines,
    Definition,
}
impl Default for View {
    fn default() -> Self {
        Self::Auto
    }
}
pub fn lines_view() -> View {
    View::Lines
}
pub struct Rendered {
    pub priority: u8,
    pub text: String,
}

fn lines(
    path: &str,
    hash: &str,
    text: &str,
    ranges: &[(usize, usize)],
    hits: &[(usize, BTreeSet<usize>)],
    context: usize,
    max_bytes: usize,
    prefix: &str,
    priority: u8,
    expand: &mut usize,
) -> Result<Vec<Rendered>> {
    let mut spans: Vec<(usize, usize, BTreeSet<usize>)> = Vec::new();
    for (line, queries) in hits {
        let start = line.saturating_sub(context);
        let end = (line + 1 + context).min(ranges.len());
        if let Some(last) = spans.last_mut() {
            if start <= last.1 {
                last.1 = last.1.max(end);
                last.2.extend(queries);
                continue;
            }
        }
        spans.push((start, end, queries.clone()));
    }
    let reserve = path.len() + FIND_HEADER_BYTES + prefix.len();
    if !spans.is_empty() && text.len() <= SMALL_FILE_BYTES && text.len() + reserve <= max_bytes {
        let covered: usize = spans
            .iter()
            .map(|(start, end, _)| ranges[end - 1].1 - ranges[*start].0)
            .sum();
        let extra = text.len() - covered;
        if extra <= *expand {
            spans = vec![(
                0,
                ranges.len(),
                spans
                    .iter()
                    .flat_map(|(_, _, q)| q.iter().copied())
                    .collect(),
            )];
            *expand -= extra;
        }
    }
    let mut result = Vec::new();
    let mut rendered_bytes = 0;
    for (start, end, queries) in spans {
        let mut at = start;
        while at < end {
            let mut next = at;
            while next < end && ranges[next].1 - ranges[at].0 + reserve <= max_bytes {
                next += 1;
            }
            if next == at {
                return Err(format!("{path}:{} exceeds search line budget; use code_read raw=true or increase max_bytes",at+1));
            }
            result.push(Rendered {
                priority,
                text: format!(
                    "queries={queries:?}\n{prefix}{}",
                    window(path, hash, text, ranges, at, next)
                ),
            });
            rendered_bytes += result.last().unwrap().text.len();
            if rendered_bytes > 64 * 1024 * 1024 {
                return Err("rendered context exceeds 64MiB; restrict query".into());
            }
            at = next;
            if result.len() > 20000 {
                return Err("search exceeds 20000 windows; restrict query".into());
            }
        }
    }
    Ok(result)
}
fn explicit_name(def: &Definition, queries: &[String], ignore_case: bool) -> bool {
    queries.iter().any(|q| {
        q.split(|c: char| !(c.is_alphanumeric() || c == '_' || c == '.'))
            .any(|part| {
                let part = part.trim_matches('.');
                if ignore_case {
                    part.to_lowercase() == def.name.to_lowercase()
                        || part.to_lowercase() == def.qualname.to_lowercase()
                } else {
                    part == def.name || part == def.qualname
                }
            })
    })
}
fn pick<'a>(defs: &'a [Definition], line: usize, view: View) -> Option<(usize, &'a Definition)> {
    defs.iter()
        .enumerate()
        .filter(|(_, d)| {
            if view == View::Auto {
                d.header_contains(line)
            } else {
                d.contains(line)
            }
        })
        .min_by_key(|(_, d)| d.end_byte - d.start_byte)
}
pub fn find_file(
    resolver: &mut Resolver,
    path: &str,
    hash: &str,
    text: &str,
    patterns: &[Regex],
    queries: &[String],
    ignore_case: bool,
    view: View,
    context: usize,
    max_bytes: usize,
    expand: &mut usize,
) -> Result<(Vec<Rendered>, usize)> {
    let ranges = line_ranges(text);
    let mut hits = Vec::new();
    for (i, (start, end)) in ranges.iter().enumerate() {
        let q: BTreeSet<_> = patterns
            .iter()
            .enumerate()
            .filter(|(_, r)| r.is_match(&text[*start..*end]))
            .map(|(i, _)| i + 1)
            .collect();
        if !q.is_empty() {
            hits.push((i, q));
        }
        if hits.len() > 100_000 {
            return Err("search exceeds 100000 matching lines in one file; restrict query".into());
        }
    }
    let count = hits.len();
    if count == 0 {
        return Ok((Vec::new(), 0));
    }
    if view == View::Lines {
        return Ok((
            lines(
                path, hash, text, &ranges, &hits, context, max_bytes, "", 0, expand,
            )?,
            count,
        ));
    }
    let defs = match resolver.resolve(path, text) {
        Resolution::Parsed(defs) => defs,
        Resolution::Fallback(reason) => {
            return Ok((
                lines(
                    path,
                    hash,
                    text,
                    &ranges,
                    &hits,
                    context,
                    max_bytes,
                    &format!("view=lines definition_complete=false reason={reason}\n"),
                    2,
                    expand,
                )?,
                count,
            ))
        }
    };
    let mut selected: BTreeMap<usize, Vec<(usize, BTreeSet<usize>)>> = BTreeMap::new();
    for (line, _) in &hits {
        if let Some((index, _)) = pick(&defs, *line, view) {
            selected.entry(index).or_default();
        }
    }
    let mut remaining = Vec::new();
    for hit in hits {
        if let Some(index) = selected
            .keys()
            .copied()
            .filter(|i| defs[*i].contains(hit.0))
            .min_by_key(|i| defs[*i].end_byte - defs[*i].start_byte)
        {
            selected.get_mut(&index).unwrap().push(hit);
        } else {
            remaining.push(hit);
        }
    }
    let mut result = Vec::new();
    for (index, hits) in selected {
        // A selected outer definition can contain hits assigned to a nested one.
        if hits.is_empty() {
            continue;
        }
        let def = &defs[index];
        let priority = if explicit_name(def, queries, ignore_case) {
            0
        } else {
            1
        };
        let q: BTreeSet<_> = hits.iter().flat_map(|(_, q)| q.iter().copied()).collect();
        let complete = format!(
            "queries={q:?}\n{}{}",
            def.metadata(true, None),
            window(path, hash, text, &ranges, def.start_line, def.end_line)
        );
        if complete.len() <= max_bytes {
            result.push(Rendered {
                priority,
                text: complete,
            });
        } else {
            // Display real matched lines; the metadata names the unresolved full span.
            result.extend(lines(
                path,
                hash,
                text,
                &ranges,
                &hits,
                context,
                max_bytes,
                &def.metadata(false, Some("definition_over_budget")),
                priority,
                expand,
            )?);
        }
    }
    result.extend(lines(
        path,
        hash,
        text,
        &ranges,
        &remaining,
        context,
        max_bytes,
        "view=lines definition_complete=false reason=non_declaration_match\n",
        2,
        expand,
    )?);
    Ok((result, count))
}
/// Expand only when the requested range belongs to one definition. Otherwise keep it.
pub fn read_definition(
    resolver: &mut Resolver,
    path: &str,
    hash: &str,
    text: &str,
    start: usize,
    end: usize,
    view: View,
    max_bytes: usize,
) -> std::result::Result<String, String> {
    let defs = match resolver.resolve(path, text) {
        Resolution::Parsed(d) => d,
        Resolution::Fallback(reason) => {
            return Err(format!(
                "view=lines definition_complete=false reason={reason}\n"
            ))
        }
    };
    let Some((_, def)) = pick(&defs, start, view) else {
        return Err("view=lines definition_complete=false reason=no_enclosing_definition\n".into());
    };
    if end > def.end_line {
        return Err(def.metadata(false, Some("range_crosses_definition")));
    }
    let output = format!(
        "{}{}",
        def.metadata(true, None),
        window(
            path,
            hash,
            text,
            &line_ranges(text),
            def.start_line,
            def.end_line
        )
    );
    if output.len() > max_bytes {
        return Err(def.metadata(false, Some("definition_over_budget")));
    }
    Ok(output)
}
