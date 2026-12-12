//! Bounded lexical candidates for an explicit description. No semantic oracle or external index.
use super::*;
use crate::syntax::{Definition, Resolution, Resolver};
const RULE: &str = "intent-lexical/4";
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
        if self
            .0
            .get(&path)
            .map(|old| old != &fingerprint)
            .unwrap_or(false)
        {
            return Err(format!("{path}: changed during intent acquisition; retry"));
        }
        self.0.insert(path, fingerprint);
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
    fn score(self, weights: &[u32]) -> u64 {
        weights
            .iter()
            .enumerate()
            .filter(|(i, _)| self.has(*i))
            .map(|(_, w)| *w as u64)
            .sum()
    }
}
/// Emit bounded words, identifier pieces, modest inflection variants, and Unicode bigrams.
/// These are lexical features, not a task-specific synonym dictionary.
fn features(text: &str, mut emit: impl FnMut(&str, u8)) -> usize {
    fn variants(full: &str, emit: &mut impl FnMut(&str, u8)) {
        if full.is_ascii() && full.len() >= 5 {
            for suffix in ["ing", "ed", "es", "s"] {
                if let Some(base) = full.strip_suffix(suffix).filter(|s| s.len() >= 3) {
                    emit(base, 2);
                }
            }
            if let Some(base) = full.strip_suffix('e').filter(|s| s.len() >= 3) {
                emit(base, 2);
            }
        }
    }
    fn word(chars: &[char], emit: &mut impl FnMut(&str, u8)) {
        let full: String = chars.iter().flat_map(|c| c.to_lowercase()).collect();
        emit(&full, 0);
        let mut first = 0;
        for i in 1..chars.len() {
            let a = chars[i - 1];
            let b = chars[i];
            let next = chars.get(i + 1);
            if (a.is_lowercase() && b.is_uppercase())
                || (a.is_uppercase()
                    && b.is_uppercase()
                    && next.map(|c| c.is_lowercase()).unwrap_or(false))
                || a.is_ascii_digit() != b.is_ascii_digit()
            {
                if first < i {
                    let piece: String = chars[first..i]
                        .iter()
                        .flat_map(|c| c.to_lowercase())
                        .collect();
                    variants(&piece, emit);
                    emit(&piece, 1);
                }
                first = i;
            }
        }
        if first > 0 && first < chars.len() {
            let piece: String = chars[first..]
                .iter()
                .flat_map(|c| c.to_lowercase())
                .collect();
            variants(&piece, emit);
            emit(&piece, 1);
        }
        variants(&full, emit);
        if !full.is_ascii() && chars.len() >= 4 {
            let lowered: Vec<_> = full.chars().collect();
            for pair in lowered.windows(2) {
                emit(&pair.iter().collect::<String>(), 3);
            }
        }
    }
    let mut chars = Vec::new();
    let mut omitted = 0;
    for token in text
        .split(|c: char| c == '_' || !(c.is_alphanumeric() || unicode_ident::is_xid_continue(c)))
    {
        if token.is_empty() {
            continue;
        }
        // Borrow ordinary lowercase words directly from the scan buffer.
        if token.len() <= MAX_WORD && token.bytes().all(|b| b.is_ascii_lowercase()) {
            emit(token, 0);
            variants(token, &mut emit);
            continue;
        }
        chars.extend(token.chars().take(MAX_WORD + 1));
        if chars.len() > MAX_WORD {
            omitted += 1;
        } else {
            word(&chars, &mut emit);
        }
        chars.clear();
    }
    omitted
}
struct Vocabulary {
    lookup: BTreeMap<String, usize>,
    kinds: Vec<u8>,
    omitted: usize,
}
impl Vocabulary {
    fn new(description: &str) -> Self {
        let mut words = BTreeMap::<String, u8>::new();
        let mut overflow = 0;
        let long_words = features(description, |word, kind| {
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
        let lookup = words
            .into_iter()
            .enumerate()
            .map(|(i, (w, _))| (w, i))
            .collect();
        Self {
            lookup,
            kinds,
            omitted,
        }
    }
    fn mask(&self, text: &str) -> Mask {
        let mut mask = Mask::default();
        features(text, |word, _| {
            if let Some(i) = self.lookup.get(word) {
                mask.set(*i);
            }
        });
        mask
    }
}
struct FileRank {
    path: String,
    hash: String,
    mask: Mask,
    path_mask: Mask,
    counts: Vec<u16>,
    lines: usize,
    score: u64,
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
        for (row, (a, b)) in lines.iter().enumerate() {
            let mask = vocab.mask(&text[*a..*b]);
            if mask.intersect(active).count() == 0 {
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
            best_tree[width + i] = Some((
                m.intersect(active).score(weights),
                std::cmp::Reverse(rows[i]),
            ));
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
/// Give a different file a turn before additional hits in the same file.
/// A similarly ranked implementation precedes a conventional Python test.
fn shortlist(
    mut pool: Vec<Candidate>,
    fallbacks: &mut BTreeMap<String, usize>,
) -> (Vec<Candidate>, bool) {
    pool.sort_by(|a, b| rank(a).cmp(&rank(b)));
    let Some(top) = pool.first() else {
        return (Vec::new(), false);
    };
    let best = top.score;
    let mut ambiguous = pool.get(1).is_some_and(|c| c.score * 100 >= best * 95);
    let mut selected: Vec<Candidate> = Vec::new();
    while !pool.is_empty() {
        let index = pool
            .iter()
            .enumerate()
            .min_by_key(|(_, c)| {
                let seen = selected.iter().filter(|s| s.path == c.path).count();
                (
                    seen,
                    std::cmp::Reverse(c.score * if c.test { 4 } else { 5 }),
                )
            })
            .unwrap()
            .0;
        let c = pool.remove(index);
        // Test weighting can promote a different leader than the raw top score.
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
    }
    (selected, ambiguous)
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
    let files = discover(workspace, paths)?;
    let mut observed = Snapshot::default();
    let mut ranked = Vec::new();
    let mut remaining = scan_limit;
    let mut skipped = Vec::new();
    let mut reason = None;
    let mut df = vec![0usize; vocab.lookup.len()];
    let mut eligible_files = 0usize;
    if !vocab.lookup.is_empty() {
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
            observed.add(path.clone(), format!("content:{}", source.hash))?;
            eligible_files += 1;
            let mut counts = vec![0u16; df.len()];
            features(&source.text, |word, _| {
                if let Some(i) = vocab.lookup.get(word) {
                    counts[*i] = counts[*i].saturating_add(1);
                }
            });
            let path_mask = vocab.mask(path);
            let mut mask = path_mask;
            for i in 0..counts.len() {
                if counts[i] > 0 {
                    mask.set(i);
                }
                if mask.has(i) {
                    df[i] += 1;
                }
            }
            if mask.count() > 0 {
                ranked.push(FileRank {
                    path: path.clone(),
                    hash: source.hash,
                    mask,
                    path_mask,
                    counts,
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
    for file in &mut ranked {
        let matched = file.mask.intersect(active);
        let coverage = matched.count() as u64;
        let tf: u64 = file
            .counts
            .iter()
            .enumerate()
            .filter(|(i, n)| **n > 0 && active.has(*i))
            .map(|(i, n)| weights[i] as u64 * (1 + u32::from((*n).min(8)).ilog2() as u64))
            .sum();
        file.score =
            (tf + file.path_mask.intersect(active).score(&weights) * 3) * (coverage + 1) * 1024
                / (8 + file.lines.max(1).ilog2() as u64);
    }
    ranked.retain(|f| f.score > 0);
    ranked.sort_by(|a, b| {
        (std::cmp::Reverse(a.score), &a.path).cmp(&(std::cmp::Reverse(b.score), &b.path))
    });
    let ranked_files = ranked.len();
    let mut primary_remaining = read_limit;
    let mut parser = Resolver::default();
    let mut pool = Vec::new();
    let mut definition_budget = 10240usize.min(max_bytes * 2 / 3);
    let mut considered = 0usize;
    let mut read_bytes = 0usize;
    let mut partial = ranked_files > MAX_PARSE_FILES;
    let mut fallbacks = BTreeMap::<String, usize>::new();
    let mut total_candidates = 0usize;
    for file in ranked.iter().take(MAX_PARSE_FILES) {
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
        let hits = Hits::new(&source.text, &lines, &vocab, &weights, active);
        partial |= hits.truncated;
        if hits.truncated {
            *fallbacks.entry("hit_line_budget".into()).or_default() += 1;
        }
        let mut candidates = Vec::new();
        let mut file_fallback = None;
        let definitions = match parser.resolve(&file.path, &source.text) {
            Resolution::Parsed(d) => Some(d),
            Resolution::Fallback(r) => {
                file_fallback = Some(r);
                None
            }
        };
        if let Some(definitions) = definitions {
            for d in definitions {
                if considered == MAX_DEFINITIONS {
                    partial = true;
                    *fallbacks
                        .entry("definition_candidate_budget".into())
                        .or_default() += 1;
                    break;
                }
                considered += 1;
                let mask = hits.range(d.start_line, d.end_line).intersect(active);
                let names = vocab.mask(&d.qualname).intersect(active);
                if mask.count() == 0 && names.count() == 0 {
                    continue;
                }
                let at = hits
                    .best(d.signature_end, d.end_line)
                    .or_else(|| hits.best(d.start_line, d.signature_end))
                    .unwrap_or(d.start_line);
                let score = (mask.score(&weights) * (mask.count() as u64 + 1)
                    + names.score(&weights) * 3)
                    * 1024
                    / (8 + (d.end_line - d.start_line).max(1).ilog2() as u64)
                    + file.score / 32;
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
                    Some(&d),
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
                        test: d.name.starts_with("test"),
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
            let nearby = hits.range(at.saturating_sub(2), at + 3).intersect(active);
            let score = if nearby.count() == 0 {
                file.score / 2
            } else {
                nearby.score(&weights) * (nearby.count() as u64 + 2) * 1024 / 10 + file.score / 16
            };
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
    let (candidates, tied) = shortlist(pool, &mut fallbacks);
    partial |= total_candidates > candidates.len();
    let ambiguous = common_only || tied;
    let mut units = Vec::new();
    let mut seeds = Vec::new();
    let mut emitted = 0usize;
    let mut test_seeds = Vec::new();
    let mut first_is_leader = false;
    // Keep unrenderable hits in ranking and ambiguity checks, but never
    // spend a result slot or issue a continuation for an impossible record.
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
            partial = true;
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
                if position == 0 && !ambiguous {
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
    let mut references = None;
    let mut reference_identity = None;
    let reference_allowance = 4096usize.min(max_bytes / 3);
    if !seeds.is_empty() && reference_allowance >= 512 {
        let score = |d: &Definition, source: &str| {
            let body = vocab.mask(source).intersect(active);
            let name = vocab.mask(&d.qualname).intersect(active);
            body.score(&weights) * (body.count() as u64 + 1) + name.score(&weights) * 3
        };
        let mut related = crate::named_context::related_from_physical(
            workspace,
            paths,
            &seeds,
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
        }
        // Without a complete pair, keep ordinary interleaving and pagination.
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
    let mut audit = json!({"status":status,"ranking":"lexical","ambiguous":ambiguous,"candidates":emitted,"scan_complete":reason.is_none()&&skipped.is_empty()&&!vocab.lookup.is_empty(),"selection_complete":!partial&&reason.is_none()&&skipped.is_empty()&&vocab.omitted==0&&!vocab.lookup.is_empty()});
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
    let mut result =
        evidence::page_intent(&units, cursor, max_bytes, &key, &revision, first_page_end)?;
    result["get"] = json!({"intent":audit});
    Ok(result)
}

#[test]
fn parser_timeout_keeps_a_marked_window_without_claiming_a_definition() {
    let source = format!("def example():\n{}", "    value = 1\n".repeat(1000));
    let mut parser = Resolver::with_test_timeout(1);
    let Resolution::Fallback(reason) = parser.resolve("api.py", &source) else {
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
