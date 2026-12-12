//! Exact Python declaration-name matches. Literal windows are retained independently.
use super::*;
use crate::{
    syntax::{Resolution, Resolver},
    workspace::Source,
};
const MAX_CANDIDATES: usize = 64;
const MAX_PARSE_FILES: usize = 16;
#[derive(Default)]
pub(super) struct Declarations {
    candidates: Vec<Candidate>,
    parsed: usize,
    fallbacks: BTreeMap<String, usize>,
}
struct Candidate {
    unit: Unit,
    queries: BTreeSet<usize>,
    seed: crate::named_context::PhysicalSeed,
    extra: usize,
    cost: usize,
}
pub(super) struct Selection {
    pub units: Vec<Unit>,
    pub coverage: Vec<BTreeSet<usize>>,
    pub notices: Vec<Unit>,
    pub seeds: Vec<crate::named_context::PhysicalSeed>,
    pub retained: usize,
    pub audit: Value,
}
impl Declarations {
    fn fallback(&mut self, reason: &str) {
        *self.fallbacks.entry(reason.into()).or_default() += 1;
    }
    pub fn file(
        &mut self,
        path: &str,
        source: &Source,
        lines: &[(usize, usize)],
        spans: &[(usize, usize, BTreeSet<usize>)],
        args: &Args,
        parser: &mut Resolver,
    ) {
        if spans.is_empty() {
            return;
        }
        if !path.ends_with(".py") {
            self.fallback("unsupported_language");
            return;
        }
        // Negative-only prefilter. A positive expansion always requires the AST name span.
        let plausible = spans.iter().any(|(start, end, _)| {
            lines[*start..*end].iter().any(|(a, b)| {
                let line = source.text[*a..*b].trim_start();
                ["def", "class", "async"].iter().any(|keyword| {
                    line.strip_prefix(keyword)
                        .map(|rest| rest.starts_with(char::is_whitespace))
                        .unwrap_or(false)
                })
            })
        }) || source.text.contains("\\\n")
            || source.text.contains("\\\r\n");
        if !plausible {
            return;
        }
        if self.parsed >= MAX_PARSE_FILES {
            self.fallback("parser_file_budget");
            return;
        }
        self.parsed += 1;
        let definitions = match parser.resolve(path, &source.text) {
            Resolution::Parsed(definitions) => definitions,
            Resolution::Fallback(reason) => {
                self.fallback(reason);
                return;
            }
        };
        for definition in definitions {
            let Some(&(first, last)) = lines.get(definition.name_line) else {
                continue;
            };
            let queries: BTreeSet<_> = args
                .queries
                .iter()
                .enumerate()
                .filter_map(|(i, q)| {
                    source.text[first..last]
                        .match_indices(q)
                        .any(|(at, _)| {
                            first + at <= definition.name_start
                                && first + at + q.len() >= definition.name_end
                        })
                        .then_some(i)
                })
                .collect();
            if queries.is_empty() {
                continue;
            }
            if self.candidates.len() >= MAX_CANDIDATES {
                self.fallback("candidate_budget");
                continue;
            }
            let body_bytes = definition.end_byte - definition.start_byte;
            // Avoid cloning an oversized definition just to discover that it cannot fit.
            let item = Block {
                path: path.into(),
                hash: source.hash.clone(),
                start: definition.start_byte,
                end: definition.end_byte,
                first_line: definition.start_line + 1,
                last_line: definition.end_line,
                file_lines: lines.len(),
                whole_file: definition.start_byte == 0 && definition.end_byte == source.text.len(),
                eof: definition.end_byte == source.text.len(),
                label: format!(
                    "definition={} kind={} language=python",
                    definition.qualname, definition.kind
                ),
                definition: true,
                source: if body_bytes <= args.max_bytes {
                    source.text[definition.start_byte..definition.end_byte].into()
                } else {
                    String::new()
                },
                omitted: false,
            };
            let unit = Unit {
                label: format!("queries={}\n", json!(queries)),
                blocks: vec![item],
            };
            let covered: usize = spans
                .iter()
                .map(|(start, end, _)| {
                    let a = lines[*start].0.max(definition.start_byte);
                    let b = lines[*end - 1].1.min(definition.end_byte);
                    b.saturating_sub(a)
                })
                .sum();
            let seed = crate::named_context::PhysicalSeed {
                path: path.into(),
                hash: source.hash.clone(),
                qualname: definition.qualname,
                start_line: definition.start_line,
                end_line: definition.end_line,
            };
            let cost = evidence::full_size_fast(&unit);
            if body_bytes > args.max_bytes || cost > args.max_bytes {
                // Keep only metadata for this candidate; no large source is retained.
                let mut unit = unit;
                unit.blocks[0].source.clear();
                self.candidates.push(Candidate {
                    unit,
                    queries,
                    seed,
                    extra: usize::MAX,
                    cost,
                });
            } else {
                self.candidates.push(Candidate {
                    unit,
                    queries,
                    seed,
                    extra: body_bytes.saturating_sub(covered),
                    cost,
                });
            }
        }
    }
    pub fn select(mut self, query_count: usize, max_bytes: usize, available: usize) -> Selection {
        let mut expansion = max_bytes.min(16384) / 2;
        let mut available = available;
        let mut chosen = BTreeSet::new();
        // Give each query one inexpensive declaration before adding alternatives.
        let mut order = Vec::new();
        for q in 0..query_count {
            if let Some((i, _)) = self
                .candidates
                .iter()
                .enumerate()
                .filter(|(i, c)| !order.contains(i) && c.queries.contains(&q))
                .min_by_key(|(_, c)| (c.extra, c.cost))
            {
                order.push(i);
            }
        }
        let mut rest: Vec<_> = (0..self.candidates.len())
            .filter(|i| !order.contains(i))
            .collect();
        rest.sort_by_key(|i| (self.candidates[*i].extra, self.candidates[*i].cost));
        order.extend(rest);
        let mut reasons = BTreeMap::new();
        for i in order {
            let c = &self.candidates[i];
            let reason = if c.extra == usize::MAX {
                Some("definition_budget")
            } else if c.extra > expansion {
                Some("expansion_budget")
            } else if c.unit.blocks[0].source.len() > available {
                Some("source_budget")
            } else {
                None
            };
            if let Some(reason) = reason {
                reasons.insert(i, reason);
            } else {
                expansion -= c.extra;
                available -= c.unit.blocks[0].source.len();
                chosen.insert(i);
            }
        }
        let mut result = Selection {
            units: Vec::new(),
            coverage: Vec::new(),
            notices: Vec::new(),
            seeds: Vec::new(),
            retained: 0,
            audit: Value::Null,
        };
        for (i, c) in self.candidates.into_iter().enumerate() {
            if chosen.contains(&i) {
                result.retained += c.unit.blocks[0].source.len();
                result.units.push(c.unit);
                result.coverage.push(c.queries);
                result.seeds.push(c.seed);
            } else {
                let reason = reasons[&i];
                *self.fallbacks.entry(reason.into()).or_default() += 1;
                let mut span = c.unit.blocks.into_iter().next().unwrap();
                span.source.clear();
                span.omitted = true;
                span.label = "definition_span".into();
                result.notices.push(Unit {
                    label: format!(
                        "declaration queries={} expansion=false reason={}\n",
                        json!(c.queries),
                        reason
                    ),
                    blocks: vec![span],
                });
            }
        }
        result.audit = json!({"expanded":result.seeds.len(),"parsed_files":self.parsed,"fallbacks":self.fallbacks,"expansion_bytes":max_bytes.min(16384)/2-expansion});
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn parser_timeout_is_an_explicit_literal_fallback_without_complete_definition() {
        let d = tempfile::tempdir().unwrap();
        let text = format!("def target():\n{}", "    value = 1\n".repeat(1000));
        std::fs::write(d.path().join("api.py"), &text).unwrap();
        let w = Workspace::new(d.path()).unwrap();
        let source = w.read("api.py").unwrap();
        let args: Args = serde_json::from_value(json!({"queries":["target"]})).unwrap();
        let lines = crate::tools::line_ranges(&text);
        let spans = vec![(0, 3, [0].into_iter().collect())];
        let mut plan = Declarations::default();
        let mut parser = Resolver::with_test_timeout(1);
        plan.file("api.py", &source, &lines, &spans, &args, &mut parser);
        let result = plan.select(1, 16000, 16000);
        assert_eq!(result.audit["fallbacks"]["parser_time_limit"], 1);
        assert!(result.units.is_empty() && result.seeds.is_empty());
    }
}
