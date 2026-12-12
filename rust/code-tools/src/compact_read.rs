//! Context-profile literal batches: preserve exact source, recover missing items, and serve targets first.
use super::*;
use crate::evidence::{Block, Unit};
use std::collections::BTreeMap;
const READ_BYTES: usize = 16 * 1024 * 1024;
fn block(
    path: &str,
    source: &crate::workspace::Source,
    start: usize,
    end: usize,
    first: usize,
    last: usize,
    raw: bool,
) -> Block {
    Block {
        path: path.into(),
        hash: source.hash.clone(),
        start,
        end,
        first_line: first,
        last_line: last,
        file_lines: source.line_count,
        whole_file: start == 0 && end == source.text.len(),
        eof: end == source.text.len(),
        label: if raw { "raw" } else { "source" }.into(),
        definition: false,
        source: source.text[start..end].into(),
        omitted: false,
    }
}
fn labeled(block: Block, label: &str) -> Unit {
    Unit {
        label: label.into(),
        blocks: vec![block],
    }
}
/// Conservative standalone charges permit exact packing without relying on omitted source.
/// Only mixed target/whole batches change chunk allocation; ordinary reads keep their plan.
struct Plan {
    units: Vec<Unit>,
    owners: Vec<usize>,
    max_bytes: usize,
    charged: usize,
    packing: bool,
    rendered: usize,
    render_limit: usize,
}
impl Plan {
    fn new(max_bytes: usize, packing: bool, render_limit: usize) -> Self {
        Self {
            units: Vec::new(),
            owners: Vec::new(),
            max_bytes,
            charged: 0,
            packing,
            rendered: 0,
            render_limit,
        }
    }
    fn remaining(&self) -> usize {
        if self.packing {
            self.max_bytes - self.charged
        } else {
            self.max_bytes
        }
    }
    fn push(&mut self, owner: usize, unit: Unit) -> Result<()> {
        let size = crate::evidence::full_size(&unit);
        if size > self.max_bytes {
            return Err("read metadata exceeds max_bytes; increase budget".into());
        }
        if size > self.render_limit.saturating_sub(self.rendered) {
            return Err("read rendering exceeds call budget; narrow files/ranges".into());
        }
        self.rendered += size;
        if size > self.max_bytes - self.charged {
            self.charged = 0;
        }
        self.charged += size;
        self.units.push(unit);
        self.owners.push(owner);
        Ok(())
    }
}
pub(crate) struct Collected {
    pub units: Vec<Unit>,
    pub owners: Vec<usize>,
    pub observed: BTreeMap<String, Option<String>>,
    pub identity: String,
    pub read_bytes: usize,
    pub missing_requests: std::collections::BTreeSet<usize>,
    batch: bool,
}
impl Collected {
    fn decorate(&self, result: &mut Value) -> Result<()> {
        if self.batch || !self.missing_requests.is_empty() {
            let deferred_results = result["details"]["deferred_results"]
                .as_u64()
                .ok_or("invalid internal page counts")? as usize;
            let end = self.units.len() - deferred_results;
            let deferred: std::collections::BTreeSet<_> =
                self.owners[end..].iter().copied().collect();
            let deferred_missing = deferred.intersection(&self.missing_requests).count();
            result["details"]["read"] = json!({
                "missing_files": self.missing_requests.len(),
                "deferred_missing_files":deferred_missing,
                "deferred_requests":deferred,
            });
        }
        Ok(())
    }
}
pub(super) fn run(workspace: &Workspace, args: Value) -> Result<Value> {
    let mut key_args = args.clone();
    key_args
        .as_object_mut()
        .ok_or("arguments must be object")?
        .remove("cursor");
    let a: Read = parse(args.clone())?;
    let collected = collect(workspace, args)?;
    let key = digest(
        format!(
            "{}:compact-read/2:{READ_BYTES}:{key_args}",
            env!("CARGO_PKG_VERSION")
        )
        .as_bytes(),
    );
    let mut result = crate::evidence::page(
        &collected.units,
        a.cursor.as_deref(),
        a.max_bytes,
        &key,
        &collected.identity,
    )?;
    collected.decorate(&mut result)?;
    Ok(result)
}
pub(crate) fn collect(workspace: &Workspace, args: Value) -> Result<Collected> {
    collect_bounded(workspace, args, usize::MAX)
}
pub(crate) fn collect_bounded(
    workspace: &Workspace,
    args: Value,
    render_limit: usize,
) -> Result<Collected> {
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
    // Preflight every request before producing evidence. Recovery is deliberately limited to
    // ENOENT, never path validation, symlinks, stale expectations, or content/read races.
    let mut sources = BTreeMap::new();
    let mut size = 0;
    let mut requests = Vec::new();
    let batch = a.files.len() > 1;
    for (index, mut spec) in a.files.into_iter().enumerate() {
        spec.path = workspace.normalize(&spec.path, false)?;
        if spec.start_line == 0 || spec.end_line < spec.start_line {
            return Err(format!("{}: invalid line range", spec.path));
        }
        if spec.raw && (spec.start_line != 1 || spec.end_line != usize::MAX) {
            return Err("raw cannot combine with line bounds".into());
        }
        if !sources.contains_key(&spec.path) {
            let source = workspace.read_optional(&spec.path)?;
            size += source.as_ref().map_or(0, |s| s.text.len());
            if size > READ_BYTES {
                return Err("read exceeds 16 MiB call budget; split files across calls".into());
            }
            sources.insert(spec.path.clone(), source);
        }
        if let Some(expected) = &spec.expected_sha256 {
            if sources[&spec.path].as_ref().map(|s| &s.hash) != Some(expected) {
                return Err(format!(
                    "{}: stale expected_sha256; reread without expectation",
                    spec.path
                ));
            }
        }
        requests.push((index, spec));
    }
    let targeted =
        |spec: &ReadFile| !spec.raw && (spec.start_line != 1 || spec.end_line != usize::MAX);
    let mixed =
        requests.iter().any(|(_, s)| targeted(s)) && requests.iter().any(|(_, s)| !targeted(s));
    // Stable within each tier. Missing entries precede unbounded reads so a large
    // first file cannot conceal either requested targets or ordinary item errors.
    requests.sort_by_key(|(_, spec)| {
        if sources[&spec.path].is_none() {
            0
        } else if targeted(spec) {
            1
        } else {
            2
        }
    });
    let mut plan = Plan::new(a.max_bytes, mixed, render_limit);
    let mut missing_requests = std::collections::BTreeSet::new();
    for (index, spec) in &requests {
        let prefix = if batch {
            format!("read request={index}\n")
        } else {
            String::new()
        };
        let Some(source) = &sources[&spec.path] else {
            missing_requests.insert(*index);
            plan.push(
                *index,
                Unit {
                    label: format!(
                        "read request={index} path={} status=not_found\n",
                        json!(spec.path)
                    ),
                    blocks: Vec::new(),
                },
            )?;
            continue;
        };
        if spec.raw {
            if spec.start_line != 1 || spec.end_line != usize::MAX {
                return Err("raw cannot combine with line bounds".into());
            }
            let mut start = 0;
            loop {
                let mut chunk_budget = plan.remaining();
                let mut end = (start
                    + chunk_budget
                        .saturating_sub(spec.path.len() + prefix.len() + 400)
                        .max(4))
                .min(source.text.len());
                while !source.text.is_char_boundary(end) {
                    end -= 1;
                }
                let mut item = labeled(block(&spec.path, source, start, end, 0, 0, true), &prefix);
                if crate::evidence::full_size(&item) > chunk_budget {
                    chunk_budget = a.max_bytes;
                    end = (start
                        + chunk_budget
                            .saturating_sub(spec.path.len() + prefix.len() + 400)
                            .max(4))
                    .min(source.text.len());
                    while !source.text.is_char_boundary(end) {
                        end -= 1;
                    }
                    item = labeled(block(&spec.path, source, start, end, 0, 0, true), &prefix);
                }
                while crate::evidence::full_size(&item) > chunk_budget && end > start {
                    end -= 1;
                    while !source.text.is_char_boundary(end) {
                        end -= 1;
                    }
                    item = labeled(block(&spec.path, source, start, end, 0, 0, true), &prefix);
                }
                if crate::evidence::full_size(&item) > chunk_budget
                    || (end == start && start < source.text.len())
                {
                    return Err("raw header exceeds budget; increase max_bytes".into());
                }
                plan.push(*index, item)?;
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
                plan.push(
                    *index,
                    labeled(
                        block(
                            &spec.path,
                            source,
                            source.text.len(),
                            source.text.len(),
                            if lines.is_empty() { 0 } else { at + 1 },
                            end,
                            false,
                        ),
                        &prefix,
                    ),
                )?;
            }
            while at < end {
                let mut chunk_budget = plan.remaining();
                let mut next = at + 1;
                let mut item = labeled(
                    block(
                        &spec.path,
                        source,
                        lines[at].0,
                        lines[at].1,
                        at + 1,
                        next,
                        false,
                    ),
                    &prefix,
                );
                if crate::evidence::full_size(&item) > chunk_budget {
                    chunk_budget = a.max_bytes;
                }
                if crate::evidence::full_size(&item) > chunk_budget {
                    return Err(format!(
                        "{}:{} exceeds line budget; use raw=true",
                        spec.path,
                        at + 1
                    ));
                }
                while next < end
                    && lines[next].1 - lines[at].0
                        <= chunk_budget.saturating_sub(spec.path.len() + prefix.len() + 400)
                {
                    next += 1;
                }
                item = labeled(
                    block(
                        &spec.path,
                        source,
                        lines[at].0,
                        lines[next - 1].1,
                        at + 1,
                        next,
                        false,
                    ),
                    &prefix,
                );
                while crate::evidence::full_size(&item) > chunk_budget && next > at + 1 {
                    next -= 1;
                    item = labeled(
                        block(
                            &spec.path,
                            source,
                            lines[at].0,
                            lines[next - 1].1,
                            at + 1,
                            next,
                            false,
                        ),
                        &prefix,
                    );
                }
                plan.push(*index, item)?;
                at = next;
            }
        }
    }
    let mut readset = String::new();
    for (path, source) in &sources {
        let current = workspace.read_optional(path)?;
        if current.as_ref().map(|s| &s.hash) != source.as_ref().map(|s| &s.hash) {
            return Err("source changed while reading; retry".into());
        }
        readset.push_str(&format!(
            "{}:{}:{}",
            path.len(),
            path,
            source.as_ref().map_or("missing", |s| s.hash.as_str())
        ));
    }
    Ok(Collected {
        units: plan.units,
        owners: plan.owners,
        observed: sources
            .into_iter()
            .map(|(p, s)| (p, s.map(|s| s.hash)))
            .collect(),
        identity: digest(readset.as_bytes()),
        read_bytes: size,
        missing_requests,
        batch,
    })
}
