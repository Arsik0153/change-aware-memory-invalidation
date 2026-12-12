//! Bounded lexical candidates for an explicit description. No semantic oracle or external index.
use super::*;
use crate::syntax::{Definition, Resolver};
#[path = "fast_features.rs"]
mod features;
use features::Scanner;
#[cfg(test)]
#[path = "fast_intent_tests.rs"]
mod oracle;

const RULE: &str = "intent-lexical/7";
const MAX_TERMS: usize = 128;
const MAX_WORD: usize = 128;
const MAX_PARSE_FILES: usize = 8;
const MAX_DEFINITIONS: usize = 8192;
// Keep multiple contenders per file until scope diversity is known.
const PER_FILE: usize = 3;
const MAX_CANDIDATES: usize = 4;
const MAX_HIT_LINES: usize = 8192;

#[derive(Default)]
struct Snapshot(BTreeMap<String, String>);
impl Snapshot {
    fn add(&mut self, path: String, fingerprint: String) -> Result<()> {
        use std::collections::btree_map::Entry;
        match self.0.entry(path) {
            Entry::Vacant(slot) => {
                slot.insert(fingerprint);
            }
            Entry::Occupied(slot) if slot.get() != &fingerprint => {
                return Err(format!(
                    "{}: changed during intent acquisition; retry",
                    slot.key()
                ));
            }
            Entry::Occupied(_) => {}
        }
        Ok(())
    }
    fn extend(&mut self, observations: BTreeMap<String, Option<String>>) -> Result<()> {
        for (path, hash) in observations {
            let hash = hash
                .ok_or_else(|| format!("{path}: disappeared during intent acquisition; retry"))?;
            self.add(path, format!("content:{hash}"))?;
        }
        Ok(())
    }
    fn validate(&self, workspace: &Workspace) -> Result<()> {
        for (path, original) in &self.0 {
            let mut fingerprint = None;
            if let Err(error) = workspace.read_observed(path, None, &mut fingerprint) {
                if !excluded(path, &error) {
                    return Err(error);
                }
            }
            if fingerprint.as_ref() != Some(original) {
                return Err(format!("{path}: changed during intent acquisition; retry"));
            }
        }
        Ok(())
    }
}
fn excluded(path: &str, error: &str) -> bool {
    let content = error.strip_prefix(&format!("{path}: ")).unwrap_or("");
    content == "not UTF-8"
        || content == "binary NUL content"
        || content.starts_with("requires regular file <=")
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct Mask([u64; 2]);
impl Mask {
    fn set(&mut self, bit: usize) {
        self.0[bit / 64] |= 1u64 << (bit % 64);
    }
    #[cfg(test)]
    fn has(self, bit: usize) -> bool {
        self.0[bit / 64] & (1u64 << (bit % 64)) != 0
    }
    fn union(self, other: Self) -> Self {
        Self([self.0[0] | other.0[0], self.0[1] | other.0[1]])
    }
    fn intersect(self, other: Self) -> Self {
        Self([self.0[0] & other.0[0], self.0[1] & other.0[1]])
    }
    fn count(self) -> u32 {
        self.0.iter().map(|n| n.count_ones()).sum()
    }
    fn indices(self) -> impl Iterator<Item = usize> {
        self.0.into_iter().enumerate().flat_map(|(lane, mut bits)| {
            std::iter::from_fn(move || {
                if bits == 0 {
                    return None;
                }
                let index = lane * 64 + bits.trailing_zeros() as usize;
                bits &= bits - 1;
                Some(index)
            })
        })
    }
    fn score(self, weights: &[u32]) -> u64 {
        #[cfg(test)]
        if oracle::REFERENCE.with(|flag| flag.get()) {
            return weights
                .iter()
                .enumerate()
                .filter(|(i, _)| self.has(*i))
                .map(|(_, w)| *w as u64)
                .sum();
        }
        self.indices().map(|i| weights[i] as u64).sum()
    }
}
struct Vocabulary {
    lookup: BTreeMap<String, usize>,
    // Reject impossible feature lengths per leading byte. Collisions
    // (lengths modulo 64) still go through the ordinary term lookup.
    lengths: [u64; 256],
    kinds: Vec<u8>,
    omitted: usize,
}
impl Vocabulary {
    fn new(description: &str) -> Self {
        let mut words = BTreeMap::<String, u8>::new();
        let mut overflow = 0;
        let long_words = Scanner::default().features(description, |word, kind| {
            if word.is_empty() {
                return;
            }
            if let Some(old) = words.get_mut(word) {
                *old = (*old).min(kind);
            } else if words.len() < 2048 {
                words.insert(word.to_owned(), kind);
            } else {
                overflow += 1;
            }
        });
        let mut words: Vec<_> = words.into_iter().collect();
        words.sort_by(|a, b| (a.1, &a.0).cmp(&(b.1, &b.0)));
        let omitted = words.len().saturating_sub(MAX_TERMS) + overflow + long_words;
        words.truncate(MAX_TERMS);
        let kinds = words.iter().map(|(_, k)| *k).collect();
        let mut lengths = [0u64; 256];
        for (word, _) in &words {
            lengths[word.as_bytes()[0] as usize] |= 1u64 << (word.len() % 64);
        }
        let lookup = words
            .into_iter()
            .enumerate()
            .map(|(i, (w, _))| (w, i))
            .collect();
        Self {
            lookup,
            lengths,
            kinds,
            omitted,
        }
    }
    fn matches(&self, scanner: &mut Scanner, text: &str, mut hit: impl FnMut(usize)) {
        #[cfg(test)]
        if oracle::REFERENCE.with(|flag| flag.get()) {
            oracle::features(text, |word, _| {
                if let Some(i) = self.lookup.get(word) {
                    hit(*i);
                }
            });
            return;
        }
        scanner.features(text, |word, _| {
            if self.lengths[word.as_bytes()[0] as usize] & (1u64 << (word.len() % 64)) != 0 {
                if let Some(i) = self.lookup.get(word) {
                    hit(*i);
                }
            }
        });
    }
    fn mask(&self, scanner: &mut Scanner, text: &str) -> Mask {
        let mut mask = Mask::default();
        self.matches(scanner, text, |i| mask.set(i));
        mask
    }
    fn counts(&self, scanner: &mut Scanner, text: &str, counts: &mut [u16]) -> Mask {
        let mut mask = Mask::default();
        self.matches(scanner, text, |i| {
            if counts[i] == 0 {
                mask.set(i);
            }
            counts[i] = counts[i].saturating_add(1);
        });
        mask
    }
}
struct FileRank {
    path: String,
    hash: String,
    content: Mask,
    path_mask: Mask,
    counts: Vec<u16>,
    lines: usize,
    score: u64,
}
fn rank_files(ranked: &mut Vec<FileRank>, weights: &[u32], active: Mask) -> usize {
    #[cfg(test)]
    if oracle::REFERENCE.with(|flag| flag.get()) {
        return oracle::rank_files(ranked, weights, active);
    }
    for file in ranked.iter_mut() {
        let content = file.content.intersect(active);
        let path = file.path_mask.intersect(active);
        let coverage = content.union(path).count() as u64;
        let tf: u64 = content
            .indices()
            .map(|i| weights[i] as u64 * (1 + u32::from(file.counts[i].min(8)).ilog2() as u64))
            .sum();
        file.score = (tf + path.score(weights) * 3) * (coverage + 1) * 1024
            / (8 + file.lines.max(1).ilog2() as u64);
    }
    ranked.retain(|f| f.score > 0);
    let ranked_files = ranked.len();
    let order = |a: &FileRank, b: &FileRank| {
        (std::cmp::Reverse(a.score), &a.path).cmp(&(std::cmp::Reverse(b.score), &b.path))
    };
    // Path breaks score ties. Only the leading files can be parsed.
    if ranked_files > MAX_PARSE_FILES {
        ranked.select_nth_unstable_by(MAX_PARSE_FILES, order);
        ranked.truncate(MAX_PARSE_FILES);
    }
    ranked.sort_by(order);
    ranked_files
}

struct Candidate {
    path: String,
    start: usize,
    end: usize,
    test: bool,
    score: u64,
    full: Option<Unit>,
    window: Option<Unit>,
    seed: Option<crate::named_context::PhysicalSeed>,
    window_reason: &'static str,
}
impl Candidate {
    fn renderable(&self) -> bool {
        self.full.is_some() || self.window.is_some()
    }
}
fn priority(score: u64, test: bool) -> u64 {
    score * if test { 4 } else { 5 }
}

// Navigation alone requires clear separation after weighting, including
// contenders discarded by the per-file cap. Pairing keeps its original rules.
#[derive(Default)]
struct NavigationScores {
    best: u64,
    second: u64,
}
impl NavigationScores {
    fn record(&mut self, score: u64, test: bool) {
        let weighted = priority(score, test);
        self.second = self.second.max(self.best.min(weighted));
        self.best = self.best.max(weighted);
    }
    fn clear(&self, leader: &Candidate) -> bool {
        priority(leader.score, leader.test) == self.best && self.second * 100 < self.best * 95
    }
}
/// Range OR queries over sparse matching lines avoid rescanning large nested definition bodies.
struct Hits {
    rows: Vec<usize>,
    tree: Vec<Mask>,
    best_tree: Vec<Option<(u64, std::cmp::Reverse<usize>)>>,
    width: usize,
    truncated: bool,
}
impl Hits {
    fn new(
        text: &str,
        lines: &[(usize, usize)],
        vocab: &Vocabulary,
        weights: &[u32],
        active: Mask,
    ) -> Self {
        let mut rows = Vec::new();
        let mut masks = Vec::new();
        let mut truncated = false;
        let mut scanner = Scanner::default();
        for (row, (a, b)) in lines.iter().enumerate() {
            let mask = vocab.mask(&mut scanner, &text[*a..*b]).intersect(active);
            if mask == Mask::default() {
                continue;
            }
            if rows.len() == MAX_HIT_LINES {
                truncated = true;
                break;
            }
            rows.push(row);
            masks.push(mask);
        }
        let width = masks.len().max(1).next_power_of_two();
        let mut tree = vec![Mask::default(); width * 2];
        let mut best_tree = vec![None; width * 2];
        for (i, m) in masks.into_iter().enumerate() {
            tree[width + i] = m;
            best_tree[width + i] = Some((m.score(weights), std::cmp::Reverse(rows[i])));
        }
        for i in (1..width).rev() {
            tree[i] = tree[i * 2].union(tree[i * 2 + 1]);
            best_tree[i] = best_tree[i * 2].max(best_tree[i * 2 + 1]);
        }
        Self {
            rows,
            tree,
            best_tree,
            width,
            truncated,
        }
    }
    fn range(&self, start: usize, end: usize) -> Mask {
        let mut a = self.rows.partition_point(|r| *r < start) + self.width;
        let mut b = self.rows.partition_point(|r| *r < end) + self.width;
        let mut result = Mask::default();
        while a < b {
            if a % 2 == 1 {
                result = result.union(self.tree[a]);
                a += 1;
            }
            if b % 2 == 1 {
                b -= 1;
                result = result.union(self.tree[b]);
            }
            a /= 2;
            b /= 2;
        }
        result
    }
    fn best(&self, start: usize, end: usize) -> Option<usize> {
        let mut a = self.rows.partition_point(|r| *r < start) + self.width;
        let mut b = self.rows.partition_point(|r| *r < end) + self.width;
        let mut best = None;
        while a < b {
            if a % 2 == 1 {
                best = best.max(self.best_tree[a]);
                a += 1;
            }
            if b % 2 == 1 {
                b -= 1;
                best = best.max(self.best_tree[b]);
            }
            a /= 2;
            b /= 2;
        }
        best.map(|(_, row)| row.0)
    }
}
fn rank(c: &Candidate) -> (std::cmp::Reverse<u64>, usize, &str, usize) {
    (
        std::cmp::Reverse(c.score),
        c.end - c.start,
        &c.path,
        c.start,
    )
}
fn offer(c: Candidate, candidates: &mut Vec<Candidate>) {
    let at = candidates.partition_point(|old| rank(old) <= rank(&c));
    if at < PER_FILE {
        candidates.insert(at, c);
        candidates.truncate(PER_FILE);
    }
}
#[derive(Default)]
struct Shortlist {
    selected: Vec<Candidate>,
    ambiguous: bool,
    rejected: Vec<Candidate>,
}

/// Give a different file a turn before additional hits in the same file.
/// A similarly ranked implementation precedes a conventional Python test.
fn shortlist(mut pool: Vec<Candidate>, fallbacks: &mut BTreeMap<String, usize>) -> Shortlist {
    // Metadata feasibility must not affect cutoff, diversity, overlap or ties.
    pool.sort_by(|a, b| rank(a).cmp(&rank(b)));
    let Some(top) = pool.first() else {
        return Shortlist::default();
    };
    let best = top.score;
    let mut ambiguous = pool.get(1).is_some_and(|c| c.score * 100 >= best * 95);
    let mut rejected = Vec::new();
    let mut selected: Vec<Candidate> = Vec::new();
    while !pool.is_empty() {
        let index = pool
            .iter()
            .enumerate()
            .min_by_key(|(_, c)| {
                let seen = selected.iter().filter(|s| s.path == c.path).count();
                (seen, std::cmp::Reverse(priority(c.score, c.test)))
            })
            .unwrap()
            .0;
        let c = pool.remove(index);
        if selected.is_empty() && !c.test {
            ambiguous |= pool
                .iter()
                .any(|other| !other.test && other.score * 100 >= c.score * 95);
        }
        let reason = if c.score * 3 < best {
            "rank_cutoff"
        } else if selected
            .iter()
            .any(|s| s.path == c.path && s.start < c.end && s.end > c.start)
        {
            "overlap_candidates"
        } else {
            selected.push(c);
            continue;
        };
        *fallbacks.entry(reason.into()).or_default() += 1;
        if c.renderable() {
            rejected.push(c);
        }
    }
    Shortlist {
        selected,
        ambiguous,
        rejected,
    }
}
fn compact_unit(
    path: &str,
    hash: &str,
    text: &str,
    lines: &[(usize, usize)],
    start: usize,
    end: usize,
    label: &str,
) -> Unit {
    let mut source = block(path, hash, text, lines, start, end);
    source.label = label.into();
    Unit {
        label: String::new(),
        blocks: vec![source],
    }
}
fn fallback_unit(
    path: &str,
    hash: &str,
    text: &str,
    lines: &[(usize, usize)],
    at: usize,
    definition: Option<&Definition>,
    reason: &'static str,
    max_bytes: usize,
) -> Option<Unit> {
    let mut first = at.saturating_sub(2);
    let mut last = (at + 3).min(lines.len());
    if let Some(d) = definition {
        // Preserve the neighboring patch context of a header-only hit.
        if at >= d.signature_end {
            first = first.max(d.start_line);
        }
        last = last.min(d.end_line);
    } else {
        // For unparsed files show a coherent paragraph without claiming a definition.
        let cap = 2048.min(max_bytes.saturating_sub(path.len() + 320));
        let blank = |i: usize| text[lines[i].0..lines[i].1].trim().is_empty();
        for _ in 0..18 {
            if first > 0 && !blank(first - 1) && lines[last - 1].1 - lines[first - 1].0 <= cap {
                first -= 1;
            }
            if last < lines.len() && !blank(last) && lines[last].1 - lines[first].0 <= cap {
                last += 1;
            }
        }
    }

    // Try the complete decorated header plus the strongest line and its neighbors.
    // Reduce context before sacrificing the header. Never concatenate across a gap.
    let mut include_header =
        definition.is_some_and(|d| lines[d.signature_end - 1].1 - d.start_byte <= max_bytes);
    let original = (first, last);
    let mut omit_line = false;
    loop {
        let mut unit = Unit::default();
        let mut start = first;
        let mut end = last;
        let mut bounds_len = 0;
        let mut annotated_len = 0;
        if let Some(d) = definition {
            let mut gap_start = d.start_line;
            if include_header {
                if first <= d.signature_end && !omit_line {
                    start = first.min(d.start_line);
                    end = last.max(d.signature_end);
                } else {
                    let mut header = block(path, hash, text, lines, d.start_line, d.signature_end);
                    header.label = "header".into();
                    unit.blocks.push(header);
                    gap_start = d.signature_end;
                }
            }
            let complete = !omit_line && start <= d.start_line && end >= d.end_line;
            unit.label = format!(
                "definition_complete={complete} full_lines={}..{} full_bytes={}..{}",
                d.start_line + 1,
                d.end_line,
                d.start_byte,
                d.end_byte
            );
            bounds_len = unit.label.len();
            if !include_header && (omit_line || start > d.start_line || end < d.signature_end) {
                unit.label.push_str(" header_incomplete=true");
            }
            if start > gap_start {
                unit.label
                    .push_str(&format!(" gap_lines={}..{}", gap_start + 1, start));
            }
            if end < d.end_line {
                unit.label
                    .push_str(&format!(" tail_omitted={}..{}", end + 1, d.end_line));
            }
            annotated_len = unit.label.len();
            unit.label.push_str(&format!(" reason={reason}\n"));
        }
        if omit_line || lines[end - 1].1 - lines[start].0 <= max_bytes {
            let mut window = block(path, hash, text, lines, start, end);
            if omit_line {
                window.source = String::new();
                window.omitted = Some("line_budget");
            } else if definition.is_none() {
                window.label = format!("source reason={reason}");
            }
            unit.blocks.push(window);
            if evidence::full_size_fast(&unit) <= max_bytes {
                return Some(unit);
            }
            // Before dropping a header or hit, trim annotations recoverable
            // from the audit and physical bounds. Never abbreviate file identity.
            if first == at && last == at + 1 {
                if definition.is_some() {
                    // The fallback reason is already counted in the audit.
                    // Keep the explicit gap and tail whenever they fit.
                    if annotated_len > bounds_len {
                        unit.label.truncate(annotated_len);
                        unit.label.push('\n');
                        if evidence::full_size_fast(&unit) <= max_bytes {
                            return Some(unit);
                        }
                    }
                    unit.label.truncate(bounds_len);
                    unit.label.push('\n');
                } else {
                    unit.blocks[0].label = "source".into();
                }
                if evidence::full_size_fast(&unit) <= max_bytes {
                    return Some(unit);
                }
                if omit_line && !include_header {
                    return None;
                }
            }
        }
        if first < at && at - first >= last - at - 1 {
            first += 1;
        } else if last > at + 1 {
            last -= 1;
        } else if include_header {
            include_header = false;
            if !omit_line {
                (first, last) = original;
            }
        } else {
            // Even the strongest line alone did not fit. Keep its coordinates
            // and recover the declaration if it can stand on its own.
            omit_line = true;
            include_header = definition.is_some_and(|d| {
                at >= d.signature_end && lines[d.signature_end - 1].1 - d.start_byte <= max_bytes
            });
        }
    }
}
fn overlaps(a: &Block, b: &Block) -> bool {
    a.path == b.path && a.hash == b.hash && a.start < b.end && b.start < a.end
}

// Keep callers, bindings, peers and links between candidates together. The
// only optional support is an isolated local helper called by the leader.
// Check the collector's units before rendering: source can mimic any record.
fn independent_helper(primary: &[Unit], link: &Unit, pointer_bytes: usize) -> bool {
    let [target, anchor] = link.blocks.as_slice() else {
        return false;
    };
    let leader = &primary[0].blocks[0];
    link.label.starts_with("relation=local_call status=static_source ")
        && target.definition
        && target.path == leader.path
        && target.hash == leader.hash
        && !primary.iter().any(|u| overlaps(target, &u.blocks[0]))
        && anchor.label == "relation_anchor"
        && anchor.path == leader.path
        && anchor.hash == leader.hash
        && leader.start < anchor.start
        && anchor.end <= leader.end
        // A separate page repeats this call site. The first alternative
        // alone must save more source bytes than the repeat and pointers.
        && anchor.source.len() + pointer_bytes < primary[1].blocks[0].source.len()
}

// Capture primary order before related units are interleaved. A test name
// alone only suggests a role. No relationship is inferred from this list.
fn navigation(
    primary: &[Unit],
    tests: &[(usize, crate::named_context::PhysicalSeed)],
    related: &[Unit],
) -> Option<String> {
    if primary.len() < 2 {
        return None;
    }
    let mut label = String::new();
    for (i, unit) in primary.iter().enumerate() {
        let [b] = unit.blocks.as_slice() else {
            return None;
        };
        if !navigation_path(&b.path) || b.omitted.is_some() {
            return None;
        }
        if i == 0 {
            if !b.definition {
                return None;
            }
            continue;
        }
        if overlaps(&primary[0].blocks[0], b) {
            return None;
        }
        let role = if tests.iter().any(|(index, _)| *index == i) {
            "test_hypothesis"
        } else if b.definition {
            "definition"
        } else {
            "window"
        };
        label.push_str(&format!(
            "deferred role={role} path={} lines={}..{}\n",
            json!(b.path),
            b.first_line,
            b.last_line
        ));
    }
    match related {
        [] => Some(label),
        [link] if independent_helper(primary, link, label.len()) => Some(label),
        _ => None,
    }
}

fn intent_page(
    units: &mut [Unit],
    cursor: Option<&str>,
    max_bytes: usize,
    key: &str,
    revision: &str,
    first_page_end: Option<usize>,
    navigation: Option<String>,
) -> Result<Value> {
    let page = |plan: &[Unit], cursor: Option<&str>, end| {
        evidence::page_intent(plan, cursor, max_bytes, key, revision, end)
    };
    let Some(label) = navigation else {
        return page(units, cursor, first_page_end);
    };
    // Reproduce the same choice on continuations. Compare actual displayed
    // first pages, including cursor and counts. The selector audit is identical.
    let mut first = page(units, None, None)?;
    let mut end = None;
    let previous = units[0].label.len();
    units[0].label.push_str(&label);
    if first["returned"] != 1 && evidence::fits_fast(&[&units[0]], max_bytes) {
        let compact = page(units, None, Some(1))?;
        if crate::display_fast_result(compact.clone()).len()
            < crate::display_fast_result(first.clone()).len()
        {
            first = compact;
            end = Some(1);
        }
    }
    if end.is_none() {
        units[0].label.truncate(previous);
    }
    match cursor {
        None => Ok(first),
        Some(_) => page(units, cursor, end),
    }
}

pub(super) fn run(
    workspace: &Workspace,
    description: &str,
    paths: &[String],
    max_bytes: usize,
    cursor: Option<&str>,
    key_args: &Value,
    read_limit: usize,
    scan_limit: usize,
) -> Result<Value> {
    let vocab = Vocabulary::new(description);
    let mut scanner = Scanner::default();
    let files = discover(workspace, paths)?;
    let mut observed = Snapshot::default();
    let mut ranked = Vec::new();
    let mut remaining = scan_limit;
    let mut skipped = Vec::new();
    let mut reason = None;
    let mut df = vec![0usize; vocab.lookup.len()];
    let mut eligible_files = 0usize;
    if !vocab.lookup.is_empty() {
        let mut counts = vec![0u16; df.len()];
        for path in &files {
            let mut fingerprint = None;
            let source = match workspace.read_observed(path, Some(&mut remaining), &mut fingerprint)
            {
                Ok(source) => source,
                Err(error) => {
                    let content = error.strip_prefix(&format!("{path}: ")).unwrap_or("");
                    if content == "scan byte budget exhausted" {
                        reason = Some("scan_budget");
                        break;
                    }
                    if excluded(path, &error) {
                        if let Some(fp) = fingerprint {
                            observed.add(path.clone(), fp)?;
                        }
                        skipped.push((path.clone(), content.to_owned()));
                        continue;
                    }
                    return Err(error);
                }
            };
            let fingerprint = fingerprint.ok_or("missing source fingerprint")?;
            observed.add(path.clone(), fingerprint)?;
            eligible_files += 1;
            let content = vocab.counts(&mut scanner, &source.text, &mut counts);
            let path_mask = vocab.mask(&mut scanner, path);
            let mask = content.union(path_mask);
            if mask != Mask::default() {
                for i in mask.indices() {
                    df[i] += 1;
                }
                ranked.push(FileRank {
                    path: path.clone(),
                    hash: source.hash,
                    content,
                    path_mask,
                    counts: std::mem::replace(&mut counts, vec![0; df.len()]),
                    lines: source.line_count,
                    score: 0,
                });
            }
        }
    }
    let weights: Vec<_> = df
        .iter()
        .enumerate()
        .map(|(i, n)| {
            if *n == 0 {
                0
            } else {
                let idf = ((eligible_files + 1) / (*n + 1)).max(1).ilog2() + 1;
                idf * 32 / (u32::from(vocab.kinds[i] >= 2) + 1)
            }
        })
        .collect();
    let mut active = Mask::default();
    for (word, i) in &vocab.lookup {
        let n = df[*i];
        let threshold = if word.chars().count() <= 3 { 2 } else { 8 };
        if n > 0 && (n * 4 <= eligible_files * 3 || eligible_files < threshold) {
            active.set(*i);
        }
    }
    let common_only = active.count() == 0 && df.iter().any(|n| *n > 0);
    let ranked_files = rank_files(&mut ranked, &weights, active);
    let mut primary_remaining = read_limit;
    let reference_allowance = 4096usize.min(max_bytes / 3);
    let retain = reference_allowance >= 512;
    #[cfg(test)]
    let retain = retain && !oracle::REFERENCE.with(|flag| flag.get());
    let mut parser = Resolver::default();
    let mut pool = Vec::new();
    let mut definition_budget = 10240usize.min(max_bytes * 2 / 3);
    let mut considered = 0usize;
    let mut read_bytes = 0usize;
    let mut scores = NavigationScores::default();
    let mut parse_failed = false;
    let mut partial = ranked_files > MAX_PARSE_FILES;
    let mut fallbacks = BTreeMap::<String, usize>::new();
    let mut total_candidates = 0usize;
    for file in ranked {
        let source = match workspace.read_budgeted(&file.path, &mut primary_remaining) {
            Ok(source) => source,
            Err(error) if error.ends_with(": scan byte budget exhausted") => {
                partial = true;
                *fallbacks.entry("candidate_read_budget".into()).or_default() += 1;
                break;
            }
            Err(error) => return Err(error),
        };
        if source.hash != file.hash {
            return Err("source changed while ranking intent candidates; retry".into());
        }
        observed.add(file.path.clone(), format!("content:{}", source.hash))?;
        let lines = crate::tools::line_ranges(&source.text);
        if lines.is_empty() {
            continue;
        }
        // The hash was checked above. A path-only match has no active line hits.
        let hit_lines: &[_] = if file.content.intersect(active) == Mask::default() {
            &[]
        } else {
            lines.as_slice()
        };
        let hits = Hits::new(&source.text, hit_lines, &vocab, &weights, active);
        partial |= hits.truncated;
        if hits.truncated {
            *fallbacks.entry("hit_line_budget".into()).or_default() += 1;
        }
        let mut candidates = Vec::new();
        let mut file_fallback = None;
        let definitions = match parser.resolve_ranked(&file.path, &source, retain) {
            Ok(d) => Some(d),
            Err(r) => {
                parse_failed |= r != "unsupported_language";
                file_fallback = Some(r);
                None
            }
        };
        if let Some(definitions) = definitions {
            for d in definitions.iter() {
                if considered == MAX_DEFINITIONS {
                    partial = true;
                    *fallbacks
                        .entry("definition_candidate_budget".into())
                        .or_default() += 1;
                    break;
                }
                considered += 1;
                let mask = hits.range(d.start_line, d.end_line);
                let names = vocab.mask(&mut scanner, &d.qualname).intersect(active);
                if mask.count() == 0 && names.count() == 0 {
                    continue;
                }
                let score = (mask.score(&weights) * (mask.count() as u64 + 1)
                    + names.score(&weights) * 3)
                    * 1024
                    / (8 + (d.end_line - d.start_line).max(1).ilog2() as u64)
                    + file.score / 32;
                let test = d.name.starts_with("test");
                scores.record(score, test);
                let span = d.end_byte - d.start_byte;
                total_candidates += 1;
                // Don't copy and format source for contenders that cannot
                // enter this file's shortlist.
                if candidates.len() == PER_FILE
                    && (
                        std::cmp::Reverse(score),
                        span,
                        file.path.as_str(),
                        d.start_byte,
                    ) >= rank(&candidates[PER_FILE - 1])
                {
                    continue;
                }
                let at = hits
                    .best(d.signature_end, d.end_line)
                    .or_else(|| hits.best(d.start_line, d.signature_end))
                    .unwrap_or(d.start_line);
                let full = (span <= definition_budget)
                    .then(|| {
                        let mut unit = compact_unit(
                            &file.path,
                            &file.hash,
                            &source.text,
                            &lines,
                            d.start_line,
                            d.end_line,
                            "definition",
                        );
                        unit.blocks[0].definition = true;
                        unit
                    })
                    .filter(|unit| evidence::full_size_fast(unit) <= max_bytes);
                let window_reason = if span > definition_budget {
                    "definition_budget"
                } else if full.is_none() {
                    "page_budget"
                } else {
                    "source_budget"
                };
                let window = fallback_unit(
                    &file.path,
                    &file.hash,
                    &source.text,
                    &lines,
                    at,
                    Some(d),
                    window_reason,
                    max_bytes,
                );
                let seed = Some(crate::named_context::PhysicalSeed {
                    path: file.path.clone(),
                    hash: file.hash.clone(),
                    qualname: d.qualname.clone(),
                    start_line: d.start_line,
                    signature_end: d.signature_end,
                    end_line: d.end_line,
                });
                offer(
                    Candidate {
                        path: file.path.clone(),
                        start: d.start_byte,
                        end: d.end_byte,
                        test,
                        score,
                        full,
                        window,
                        seed,
                        window_reason,
                    },
                    &mut candidates,
                );
            }
        }
        if candidates.is_empty() {
            let at = hits.best(0, lines.len()).unwrap_or(0);
            let reason = file_fallback.unwrap_or(if file.path.ends_with(".py") {
                "file_window"
            } else {
                "unsupported_language"
            });
            // Score the visible neighborhood on the same scale as a short
            // definition. Scattered hits elsewhere in a file provide weak support.
            let nearby = hits.range(at.saturating_sub(2), at + 3);
            let score = if nearby.count() == 0 {
                file.score / 2
            } else {
                nearby.score(&weights) * (nearby.count() as u64 + 2) * 1024 / 10 + file.score / 16
            };
            scores.record(score, false);
            let unit = fallback_unit(
                &file.path,
                &file.hash,
                &source.text,
                &lines,
                at,
                None,
                reason,
                max_bytes,
            );
            total_candidates += 1;
            offer(
                Candidate {
                    path: file.path.clone(),
                    start: lines[at].0,
                    end: lines[at].1,
                    test: false,
                    score,
                    full: None,
                    window: unit,
                    seed: None,
                    window_reason: reason,
                },
                &mut candidates,
            );
        }
        pool.extend(candidates);
    }
    if ranked_files > MAX_PARSE_FILES {
        *fallbacks.entry("file_candidate_budget".into()).or_default() +=
            ranked_files - MAX_PARSE_FILES;
    }
    if total_candidates > pool.len() {
        fallbacks.insert("per_file_budget".into(), total_candidates - pool.len());
    }
    let Shortlist {
        selected: mut candidates,
        ambiguous: tied,
        rejected,
    } = shortlist(pool, &mut fallbacks);
    let ambiguous = common_only || tied;
    let clear = candidates.first().is_some_and(|c| scores.clear(c));
    // Only retry when the entire original shortlist lacks even standalone
    // metadata. Record those exclusions just as the emission loop would.
    // A retry can supply reference seeds but never a pair or pointers.
    let mut rescue = None;
    if !rejected.is_empty() && !candidates.iter().any(Candidate::renderable) {
        partial = true;
        fallbacks.insert("metadata_budget".into(), candidates.len());
        let available = rejected.len();
        let mut exclusions = BTreeMap::new();
        let retry = shortlist(rejected, &mut exclusions);
        rescue = Some((available, retry.ambiguous, exclusions));
        candidates = retry.selected;
    }
    let mut units = Vec::new();
    let mut seeds = Vec::new();
    let mut emitted = 0usize;
    let mut test_seeds = Vec::new();
    let mut first_is_leader = false;
    for (position, candidate) in candidates.into_iter().enumerate() {
        let full = candidate
            .full
            .filter(|u| u.blocks[0].source.len() <= definition_budget);
        let used_window = full.is_none();
        let Some(unit) = full.or(candidate.window) else {
            partial = true;
            *fallbacks.entry("metadata_budget".into()).or_default() += 1;
            continue;
        };
        if emitted >= MAX_CANDIDATES {
            *fallbacks.entry("candidate_budget".into()).or_default() += 1;
            continue;
        }
        let omitted = unit.blocks.iter().any(|b| b.omitted.is_some());
        if omitted {
            partial = true;
            *fallbacks.entry("line_budget".into()).or_default() += 1;
        }
        if used_window {
            *fallbacks.entry(candidate.window_reason.into()).or_default() += 1;
        }
        let size = unit.blocks.iter().map(|b| b.source.len()).sum::<usize>();
        if size > read_limit.saturating_sub(read_bytes) {
            partial = true;
            *fallbacks.entry("source_budget".into()).or_default() += 1;
            break;
        }
        if let Some(seed) = candidate.seed {
            if !used_window {
                definition_budget -= size;
            } else if !unit.blocks.iter().any(|b| {
                b.omitted.is_none() && b.start <= candidate.start && b.end >= candidate.end
            }) {
                partial = true;
            }
            if candidate.test {
                test_seeds.push((emitted, seed));
            } else {
                if position == 0 && !ambiguous && rescue.is_none() {
                    let first = &unit.blocks[0];
                    first_is_leader = !omitted
                        && first.first_line <= seed.start_line + 1
                        && first.last_line >= seed.signature_end;
                }
                seeds.push(seed);
            }
        }
        read_bytes += size;
        emitted += 1;
        units.push(unit);
    }
    // Tests already selected as primary evidence still need their import and
    // call-site context, so prefer discovering them as callers of the seeds.
    if seeds.is_empty() {
        seeds = test_seeds.iter().map(|(_, seed)| seed.clone()).collect();
    }
    let mut first_page_end = None;
    let mut pointers = None;
    let mut references = None;
    let mut reference_identity = None;
    let scan_complete = reason.is_none() && skipped.is_empty() && !vocab.lookup.is_empty();
    // A fully traversed pool can still lose candidates to deliberate
    // selection limits. Pointers describe only the units actually collected.
    let traversed = scan_complete && !partial && vocab.omitted == 0 && !parse_failed;
    partial |= total_candidates > emitted;
    let selection_complete = scan_complete && !partial && vocab.omitted == 0;
    if !seeds.is_empty() && reference_allowance >= 512 {
        let score = |d: &Definition, source: &str| {
            let mut scratch = Scanner::default();
            let body = vocab.mask(&mut scratch, source).intersect(active);
            let name = vocab.mask(&mut scratch, &d.qualname).intersect(active);
            body.score(&weights) * (body.count() as u64 + 1) + name.score(&weights) * 3
        };
        let mut related = crate::named_context::related_from_physical(
            workspace,
            paths,
            &seeds,
            parser,
            crate::named_context::IntentPlan {
                first_is_leader,
                primary: &units,
                tests: &test_seeds,
                max_bytes,
                score: &score,
            },
            reference_allowance,
            primary_remaining.min(read_limit.saturating_sub(read_bytes)),
            remaining,
        )?;
        if related.scan_bytes > remaining
            || related.audit["secondary_charged_bytes"]
                .as_u64()
                .unwrap_or(0)
                > reference_allowance as u64
        {
            return Err("intent reference budget exceeded".into());
        }
        reference_identity = Some(related.identity);
        observed.extend(related.observed)?;
        read_bytes += related.read_bytes;
        if let Some(selected) = related.selected_test {
            let test = related.units.remove(selected.related_index);
            if let Some(index) = selected.primary_index {
                units.remove(index);
            }
            units.insert(1, test);
            first_page_end = Some(2);
        } else if first_is_leader
            && traversed
            && clear
            && related.audit["candidate_scan_complete"] == true
            // Clipped blocks can rely on page-local coverage by another
            // unit. Never separate them from that covering source.
            && related.audit["source_blocks_clipped"] == 0
            && related.audit["unresolved"]["test_support_budget"].is_null()
            && related.audit["unresolved"]["test_page_budget"].is_null()
        {
            pointers = navigation(&units, &test_seeds, &related.units);
        }
        // Keep ordinary interleaving even when a pointer precedes the tail.
        let at = units.len().min(2);
        units.splice(at..at, related.units);
        references = Some(related.audit);
    } else if !seeds.is_empty() {
        fallbacks.insert("reference_budget".into(), seeds.len());
    }
    let status = if emitted > 0 {
        "candidates"
    } else if common_only {
        "ambiguous"
    } else if reason.is_some()
        || partial
        || !skipped.is_empty()
        || vocab.omitted > 0
        || vocab.lookup.is_empty()
    {
        "unresolved"
    } else {
        "no_match"
    };
    if units.is_empty() {
        let why = if vocab.lookup.is_empty() {
            "no_searchable_terms"
        } else if common_only {
            "terms_too_common"
        } else if reason.is_some() || partial || !skipped.is_empty() || vocab.omitted > 0 {
            "selection_incomplete"
        } else {
            "no_shared_terms"
        };
        units.push(Unit {
            label: format!("intent status={status} reason={why}\n"),
            blocks: Vec::new(),
        });
    }
    observed.validate(workspace)?;
    if read_bytes > read_limit {
        return Err("intent source budget exceeded".into());
    }
    let mut audit = json!({"status":status,"ranking":"lexical","ambiguous":ambiguous,"candidates":emitted,"scan_complete":scan_complete,"selection_complete":selection_complete});
    if let Some((available, tied, exclusions)) = rescue {
        audit["rescue"] = json!({
            "reason":"metadata_budget", "ambiguous":tied, "candidates":emitted,
            "filtered_candidates":available-emitted, "fallbacks":exclusions
        });
    }
    let filtered = total_candidates - emitted;
    if filtered > 0 {
        audit["filtered_candidates"] = json!(filtered);
    }
    if reason.is_some() || partial || !skipped.is_empty() {
        audit["scanned_files"] = json!(eligible_files);
        audit["scope_files"] = json!(files.len());
    }
    if let Some(reason) = reason {
        audit["reason"] = json!(reason);
    } else if vocab.lookup.is_empty() {
        audit["reason"] = json!("no_searchable_terms");
    } else if common_only {
        audit["reason"] = json!("terms_too_common");
    }
    if !skipped.is_empty() {
        let mut counts = BTreeMap::<&str, usize>::new();
        for (_, why) in &skipped {
            let kind = if why == "not UTF-8" {
                "non_utf8"
            } else if why == "binary NUL content" {
                "binary"
            } else {
                "oversize_or_nonregular"
            };
            *counts.entry(kind).or_default() += 1;
        }
        audit["skipped"] = json!({"counts":counts,"sample":skipped.iter().take(3).map(|(path,why)|json!({"path":path,"reason":why})).collect::<Vec<_>>()});
    }
    if !fallbacks.is_empty() {
        audit["fallbacks"] = json!(fallbacks);
    }
    if vocab.omitted > 0 {
        audit["query_features_omitted"] = json!(vocab.omitted);
    }
    if let Some(refs) = references {
        audit["references"] = json!({"found":refs["found"],"deferred":refs["deferred"],"clipped":refs["source_blocks_clipped"],"scan_complete":refs["candidate_scan_complete"],"exhaustive":false});
        // Legacy deferred counts refer to links excluded from the plan.
        // Only details.deferred_results can be followed with the cursor.
        audit["references"]["omitted"] = refs["deferred"].clone();
        if refs["unresolved"]
            .as_object()
            .is_some_and(|m| !m.is_empty())
        {
            audit["references"]["unresolved"] = refs["unresolved"].clone();
        }
        if refs["seed_deferred"].as_u64().unwrap_or(0) > 0 {
            audit["references"]["seed_deferred"] = refs["seed_deferred"].clone();
        }
    }
    audit["first_page"] = json!(if first_page_end.is_some() {
        "implementation_and_test"
    } else if ambiguous {
        "ambiguous"
    } else if !first_is_leader {
        "no_usable_leading_definition"
    } else if reference_allowance < 512 {
        "reference_budget"
    } else if audit["references"]["unresolved"]["test_support_budget"].is_number()
        || audit["references"]["unresolved"]["test_page_budget"].is_number()
    {
        "test_budget"
    } else {
        "no_direct_test_found"
    });
    let key = digest(
        format!(
            "{}:{RULE}:{read_limit}:{scan_limit}:{key_args}",
            env!("CARGO_PKG_VERSION")
        )
        .as_bytes(),
    );
    let revision = digest(
        format!(
            "{files:?}:{:?}:{skipped:?}:{audit}:{reference_identity:?}",
            observed.0
        )
        .as_bytes(),
    );
    let mut result = intent_page(
        &mut units,
        cursor,
        max_bytes,
        &key,
        &revision,
        first_page_end,
        pointers,
    )?;
    result["get"] = json!({"intent":audit});
    Ok(result)
}

#[test]
fn parser_timeout_keeps_a_marked_window_without_claiming_a_definition() {
    let source = format!("def example():\n{}", "    value = 1\n".repeat(1000));
    let mut parser = Resolver::with_test_timeout(1);
    let crate::syntax::Resolution::Fallback(reason) = parser.resolve("api.py", &source) else {
        panic!("expected the forced timeout");
    };
    assert_eq!(reason, "parser_time_limit");
    let unit = fallback_unit(
        "api.py",
        &digest(source.as_bytes()),
        &source,
        &crate::tools::line_ranges(&source),
        0,
        None,
        reason,
        16000,
    )
    .unwrap();
    let b = &unit.blocks[0];
    assert!(!b.definition && b.omitted.is_none());
    assert!(b.label.contains("reason=parser_time_limit"));
    assert_eq!(b.source, source[b.start..b.end]);
}

#[test]
fn navigation_compares_display_bytes_and_binds_both_label_and_boundary() {
    let source = "def example(): return True\n";
    let hash = digest(source.as_bytes());
    let lines = crate::tools::line_ranges(source);
    let mut leader = compact_unit("main.py", &hash, source, &lines, 0, 1, "definition");
    leader.blocks[0].definition = true;
    let other = format!("def another(): return '{}'\n", "a".repeat(380));
    let more = compact_unit(
        "other.py",
        &digest(other.as_bytes()),
        &other,
        &crate::tools::line_ranges(&other),
        0,
        1,
        "definition",
    );
    let original = vec![leader, more];
    let budget = 1024;
    let ordinary = evidence::page_intent(&original, None, budget, "k", "r", None).unwrap();
    let bare = evidence::page_intent(&original, None, budget, "k", "r", Some(1)).unwrap();
    let overhead_limit =
        crate::display_fast_result(ordinary.clone()).len() - crate::display_fast_result(bare).len();
    let label = |len: usize| "x".repeat(len - 1) + "\n";
    let mut plan = original.clone();
    let compact = intent_page(
        &mut plan,
        None,
        budget,
        "k",
        "r",
        None,
        Some(label(overhead_limit - 1)),
    )
    .unwrap();
    assert_eq!(
        crate::display_fast_result(compact.clone()).len() + 1,
        crate::display_fast_result(ordinary.clone()).len()
    );
    assert_eq!(compact["returned"], 1);
    let cursor = compact["continuation"].as_str().unwrap();
    assert!(evidence::page_intent(&original, Some(cursor), budget, "k", "r", Some(1)).is_err());
    assert!(evidence::page_intent(&plan, Some(cursor), budget, "k", "r", None).is_err());
    for len in [overhead_limit, budget] {
        let mut fallback = original.clone();
        let page = intent_page(
            &mut fallback,
            None,
            budget,
            "k",
            "r",
            None,
            Some(label(len)),
        )
        .unwrap();
        assert_eq!(page, ordinary);
        assert_eq!(fallback[0].label, original[0].label);
    }
}
