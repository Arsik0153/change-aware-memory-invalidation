//! Call-local Python landmarks. No binding inference or target imports.
use crate::{
    named_context::{validate_names, MAX_SCAN_BYTES},
    syntax::{Definition, Resolution, Resolver},
    workspace::{Result, Workspace, MAX_FILE},
};
use regex::Regex;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub const DEFAULT_BYTES: usize = 7168;
const MAX_PARSES: usize = 24;
const MAX_DEFS: usize = 12;
const MAX_TESTS: usize = 3;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Args {
    names: Vec<String>,
    #[serde(default = "default_bytes")]
    max_bytes: usize,
}
fn default_bytes() -> usize {
    DEFAULT_BYTES
}

struct Hit {
    rank: usize,
    title: String,
    body: String,
}

// Retain only the best few hits in query order, with stable path/line ties.
fn keep(hits: &mut Vec<Hit>, hit: Hit, limit: usize) {
    let pos = hits.partition_point(|h| h.rank <= hit.rank);
    if pos < limit {
        hits.insert(pos, hit);
        hits.truncate(limit);
    }
}

fn test_file(path: &str) -> bool {
    let file = path.rsplit('/').next().unwrap();
    file.starts_with("test_")
        || file.ends_with("_test.py")
        || matches!(file, "test.py" | "tests.py")
}

// Keep exact physical lines at both ends, including implementation after long docstrings.
fn excerpt(source: &str, budget: usize) -> String {
    if source.len() <= budget {
        return source.to_owned();
    }
    let half = budget.saturating_sub(4) / 2;
    let first = source.as_bytes()[..half]
        .iter()
        .rposition(|&b| b == b'\n')
        .map_or(0, |i| i + 1);
    let tail = source.len() - half;
    let last = source.as_bytes()[tail..]
        .iter()
        .position(|&b| b == b'\n')
        .map_or(source.len(), |i| tail + i + 1);
    format!("{}...\n{}", &source[..first], &source[last..])
}

fn outline(class: &Definition, defs: &[Definition], body: &str) -> String {
    let mut result = String::new();
    for line in body
        .split_inclusive('\n')
        .take(class.header_end - class.start_line)
    {
        if result.len() + line.len() > 320 {
            result.push_str("...\n");
            break;
        }
        result.push_str(line);
    }
    result.push_str("methods:");
    for d in defs.iter().filter(|d| {
        class.contains(d.start_line)
            && d.kind.ends_with("method")
            && d.qualname.rsplit_once('.').map(|(owner, _)| owner) == Some(&class.qualname)
    }) {
        let item = format!(" {}:{}", d.name, d.start_line + 1);
        if result.len() + item.len() > 896 {
            result.push_str(" ...");
            break;
        }
        result.push_str(&item);
    }
    result.push('\n');
    result
}

fn definitions(hits: &mut Vec<Hit>, names: &[String], path: &str, text: &str, defs: &[Definition]) {
    let mut matches: Vec<_> = defs
        .iter()
        .filter_map(|d| {
            let rank = names.iter().enumerate().find_map(|(i, name)| {
                let mut parts = name.rsplit('.');
                let leaf = parts.next().unwrap();
                let owner = parts.next();
                if leaf == d.name
                    && (owner.is_none()
                        || d.qualname.rsplit('.').nth(1) == owner
                        || (d.qualname == d.name
                            && path.split(['/', '.']).any(|s| Some(s) == owner)))
                {
                    Some(2 * i)
                } else if d.kind == "class" && owner == Some(&d.name) {
                    Some(2 * i + 1)
                } else {
                    None
                }
            })?;
            Some((rank, d))
        })
        .collect();
    matches.sort_by_key(|(rank, _)| *rank);
    for &(rank, d) in matches.iter().take(MAX_DEFS) {
        // For an existing qualified method the method itself is the useful window.
        if rank % 2 == 1
            && matches
                .iter()
                .any(|&(r, m)| r == rank - 1 && d.contains(m.start_line))
        {
            continue;
        }
        let source = &text[d.start_byte..d.end_byte];
        let body = if d.kind == "class" && source.len() > 768 {
            outline(d, defs, source)
        } else {
            excerpt(source, 4608)
        };
        let kind = if path.ends_with(".pyi") {
            "stub"
        } else {
            d.kind
        };
        keep(
            hits,
            Hit {
                rank,
                title: format!(
                    "{kind} {} {}:{}-{}\n",
                    d.qualname,
                    json!(path),
                    d.start_line + 1,
                    d.end_line
                ),
                body,
            },
            MAX_DEFS,
        );
    }
}

// A syntax error elsewhere in a file (including newer stub syntax) need
// not hide the requested signature. These lines have no verified scope.
fn candidates(
    hits: &mut Vec<Hit>,
    path: &str,
    text: &str,
    decl: &Regex,
    ranks: &BTreeMap<&str, usize>,
) {
    let mut lines = text.split_inclusive('\n').enumerate();
    let mut remaining = MAX_DEFS;
    while let Some((start, line)) = lines.next() {
        let Some(m) = decl.captures(line) else {
            continue;
        };
        let mut body = excerpt(line, 512);
        let mut end = start;
        if line.trim_end().ends_with('(') {
            for (i, next) in lines.clone().take(7) {
                if body.len() + next.len() > 512 || decl.is_match(next) {
                    break;
                }
                body.push_str(next);
                end = i;
                if next.trim_start().starts_with(')') {
                    break;
                }
            }
        }
        keep(
            hits,
            Hit {
                rank: ranks[&m[1]],
                title: format!(
                    "candidate {} {}:{}-{}\n",
                    &m[1],
                    json!(path),
                    start + 1,
                    end + 1
                ),
                body,
            },
            MAX_DEFS,
        );
        remaining -= 1;
        if remaining == 0 {
            break;
        }
    }
}

fn tests(
    hits: &mut [Vec<Hit>],
    path: &str,
    text: &str,
    words: &Regex,
    ranks: &BTreeMap<&str, usize>,
) {
    let mut best: Vec<Vec<Hit>> = (0..hits.len()).map(|_| Vec::new()).collect();
    for (i, line) in text.lines().enumerate() {
        if line.len() > 320 {
            continue;
        }
        let Some(rank) = words.find_iter(line).map(|m| ranks[m.as_str()]).min() else {
            continue;
        };
        let trimmed = line.trim_start();
        if trimmed.starts_with('#') {
            continue;
        }
        let import = trimmed.starts_with("import ") || trimmed.starts_with("from ");
        let best = &mut best[rank / 2];
        let rank = usize::from(import) * 64
            + usize::from(!test_file(path)) * 32
            + rank * 2
            + usize::from(!line.contains('('));
        if best.len() < 2 || best[1].rank > rank {
            keep(
                best,
                Hit {
                    rank,
                    title: format!("test {}:{}\n", json!(path), i + 1),
                    body: format!("{line}\n"),
                },
                2,
            );
        }
    }
    for (out, group) in hits.iter_mut().zip(best) {
        for hit in group {
            keep(out, hit, MAX_TESTS);
        }
    }
}

pub fn run(workspace: &Workspace, args: Value) -> Result<Value> {
    if !args.is_object() {
        return Err("arguments must be object".into());
    }
    let a: Args =
        serde_json::from_value(args).map_err(|_| "expected names and optional max_bytes")?;
    validate_names(&a.names)
        .map_err(|_| "expected 1..8 dotted Python names, up to 256 bytes each")?;
    if !(512..=8192).contains(&a.max_bytes) {
        return Err("max_bytes must be 512..8192".into());
    }
    let mut ranks = BTreeMap::new();
    for (i, name) in a.names.iter().enumerate() {
        for (j, part) in name.rsplit('.').take(2).enumerate() {
            ranks.entry(part).or_insert(2 * i + j);
        }
    }
    let terms = ranks
        .keys()
        .map(|s| regex::escape(s))
        .collect::<Vec<_>>()
        .join("|");
    let words = Regex::new(&format!(r"\b(?:{terms})\b")).map_err(|e| e.to_string())?;
    let decl = Regex::new(&format!(
        r"(?m)^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+({terms})\b"
    ))
    .map_err(|e| e.to_string())?;
    let mut resolver = Resolver::default();
    let mut defs = Vec::new();
    let mut examples = Vec::new();
    examples.resize_with(a.names.len(), Vec::new);
    let (mut scanned, mut parses, mut skipped) = (0, 0, 0);
    for path in workspace.focus_files()? {
        if scanned >= MAX_SCAN_BYTES {
            skipped += 1;
            continue;
        }
        let text = match workspace.read(&path) {
            Ok(source) => source.text,
            Err(e)
                if e.contains("not UTF-8")
                    || e.contains("binary NUL")
                    || e.contains("requires regular file <=") =>
            {
                scanned += MAX_FILE as usize;
                skipped += 1;
                continue;
            }
            Err(e) => return Err(e),
        };
        scanned += text.len();
        let text = text.strip_prefix('\u{feff}').unwrap_or(&text);
        if scanned > MAX_SCAN_BYTES {
            skipped += 1;
        } else if path.ends_with(".py")
            && (test_file(&path) || path.split('/').any(|p| matches!(p, "test" | "tests")))
        {
            tests(&mut examples, &path, text, &words, &ranks);
        } else if decl.is_match(text) {
            if parses == MAX_PARSES {
                skipped += 1;
                continue;
            }
            parses += 1;
            match resolver.resolve_python(text) {
                Resolution::Parsed(items) => definitions(&mut defs, &a.names, &path, text, &items),
                Resolution::Fallback(_) => candidates(&mut defs, &path, text, &decl, &ranks),
            }
        }
    }
    let mut result = json!({"status":"partial","details":{"skipped_count":skipped}});
    let mut text = String::from(
        "Partial name matches. Expand with code_read (ranges) or code_context (definitions).\n",
    );
    let budget = a.max_bytes - crate::display_result(&result).len() - text.len();
    let mut tail = String::new();
    // Give each query its first example before adding repeats.
    let mut used = 0;
    for index in 0..MAX_TESTS {
        for group in &examples {
            let Some(hit) = group.get(index) else {
                continue;
            };
            if used == MAX_TESTS {
                break;
            }
            if hit.rank <= group[0].rank + 1
                && tail.len() + hit.title.len() + hit.body.len() <= budget / 4
            {
                tail.push_str(&hit.title);
                tail.push_str(&hit.body);
                used += 1;
            }
        }
    }
    let mut left = budget - tail.len();
    if defs.is_empty() {
        text.push_str("No matching source definition found.\n");
    }
    for hit in defs {
        if hit.title.len() + 5 > left {
            continue;
        }
        let body = excerpt(&hit.body, left - hit.title.len() - 1);
        text.push_str(&hit.title);
        text.push_str(&body);
        if !body.ends_with('\n') {
            text.push('\n');
        }
        left -= hit.title.len() + body.len() + usize::from(!body.ends_with('\n'));
    }
    text.push_str(&tail);
    result["text"] = json!(text);
    Ok(result)
}
