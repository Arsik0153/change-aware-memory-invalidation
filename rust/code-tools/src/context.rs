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
type Hit = (usize, BTreeSet<usize>);

fn lines(
    path: &str,
    hash: &str,
    text: &str,
    ranges: &[(usize, usize)],
    hits: &[Hit],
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

// Hits are in line order. Visit only the hits inside each candidate span,
// breaking equal byte lengths by the original definition order, as in pick.
fn pick_hits(
    defs: &[Definition],
    hits: &[Hit],
    view: View,
    candidates: impl IntoIterator<Item = usize>,
) -> Vec<Option<usize>> {
    let rank = |i: usize| (defs[i].end_byte - defs[i].start_byte, i);
    let mut owners = vec![None; hits.len()];
    for i in candidates {
        let def = &defs[i];
        let end = if view == View::Auto {
            def.header_end
        } else {
            def.end_line
        };
        let from = hits.partition_point(|(line, _)| *line < def.start_line);
        let to = hits.partition_point(|(line, _)| *line < end);
        for owner in &mut owners[from..to] {
            if owner.map_or(true, |previous| rank(i) < rank(previous)) {
                *owner = Some(i);
            }
        }
    }
    owners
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
    let mut owners = pick_hits(&defs, &hits, view, 0..defs.len());
    if view == View::Auto {
        // A selected header also covers body hits, including those inside
        // nested definitions whose own headers did not match.
        let selected: BTreeSet<_> = owners.into_iter().flatten().collect();
        owners = pick_hits(&defs, &hits, View::Definition, selected);
    }
    let mut selected: BTreeMap<usize, Vec<Hit>> = BTreeMap::new();
    let mut remaining = Vec::new();
    for (hit, owner) in hits.into_iter().zip(owners) {
        if let Some(index) = owner {
            selected.entry(index).or_default().push(hit);
        } else {
            remaining.push(hit);
        }
    }
    let mut result = Vec::new();
    for (index, hits) in selected {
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

#[test]
fn batched_picks_match_single_line_picks_including_equal_spans() {
    let text = "@tag\ndef outer():\n    def inner():\n        pass\n    return inner\nafter = 1";
    let Resolution::Parsed(mut defs) = Resolver::default().resolve("nested.py", text) else {
        panic!("Python parse failed");
    };
    defs.push(defs[1].clone());
    let hits: Vec<Hit> = (0..text.lines().count())
        .map(|line| (line, BTreeSet::new()))
        .collect();
    for view in [View::Auto, View::Definition] {
        let expected: Vec<_> = hits
            .iter()
            .map(|(line, _)| pick(&defs, *line, view).map(|(index, _)| index))
            .collect();
        assert_eq!(pick_hits(&defs, &hits, view, 0..defs.len()), expected);
    }
}
