//! Admission and scheduling only. The resolver still proves each edge.
use super::*;
use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::sync::OnceLock;

fn layout(path: &str) -> bool {
    let file = path.rsplit('/').next().unwrap_or(path);
    file.starts_with("test_")
        || file.ends_with("_test.py")
        || file == "tests.py"
        || path.split('/').any(|p| matches!(p, "test" | "tests"))
}

struct Focus {
    qualified: String,
    name: String,
}

impl Focus {
    fn new(session: &Session, leader: &Target) -> Self {
        let d = definition(session, leader);
        let module = leader.location.label();
        Self {
            qualified: format!("{module}.{}", d.qualname),
            name: d.name.clone(),
        }
    }

    // Expand only for ranking. In particular a relative path, re-export,
    // ambiguous root or shadowed alias still needs normal binding resolution.
    fn spelling(
        &self,
        session: &Session,
        location: &Location,
        base: &str,
        item: &str,
        alias: &str,
    ) -> Option<(bool, String)> {
        if base.len() + item.len() + alias.len() > 512 {
            return None;
        }
        let imported = if base.is_empty() {
            item.to_owned()
        } else {
            format!(
                "{}.{item}",
                session.relative(location, base).ok()?.join(".")
            )
        };
        if let Some(tail) = self.qualified.strip_prefix(&imported) {
            if tail.is_empty() || tail.starts_with('.') {
                return Some((true, format!("{alias}{tail}")));
            }
        }
        // A first-party facade may re-export this name. Leave the proof to
        // the resolver, including ambiguity between the two source roots.
        if item == self.name
            && (base.starts_with('.')
                || !session.top_modules(imported.split('.').next()?).is_empty())
        {
            return Some((false, alias.into()));
        }
        None
    }

    // A cheap lexical hint on the scan buffer, never a second Python parse.
    // Keep the original token superset even for syntax this hint misses.
    fn rank(&self, session: &Session, location: &Location, text: &str) -> (u8, bool) {
        static NOISE: OnceLock<regex::Regex> = OnceLock::new();
        let text = NOISE
            .get_or_init(|| {
                regex::Regex::new(r#"(?s:""".*?"""|'''.*?''')|#[^\n]*|"[^"\n]*"|'[^'\n]*'"#)
                    .unwrap()
            })
            .replace_all(text, " ");
        let mut aliases = BTreeMap::new();
        let mut test_indent = None;
        let mut parameters = "";
        let mut best = (0, false);
        let mut continued = None;
        for line in text.lines() {
            let code = line.trim_start();
            if code.is_empty() {
                continue;
            }
            let indent = line.len() - code.len();
            if test_indent.is_some_and(|start| indent <= start) {
                test_indent = None;
                parameters = "";
            }
            let import = continued.take().map(|base| (base, code)).or_else(|| {
                code.strip_prefix("from ")
                    .and_then(|s| s.split_once(" import "))
                    .or_else(|| code.strip_prefix("import ").map(|s| ("", s)))
            });
            if let Some((base, items)) = import {
                if (items.contains('(') || code == items) && !items.contains(')') {
                    continued = Some(base);
                }
                for item in items.trim_matches(&['(', ')'][..]).split(',') {
                    let mut parts = item.split_whitespace();
                    let Some(name) = parts.next() else { continue };
                    let alias = match (parts.next(), parts.next()) {
                        (Some("as"), Some(alias)) => alias,
                        _ => name,
                    };
                    if aliases.len() < MAX_LINKS {
                        if let Some((exact, spelling)) =
                            self.spelling(session, location, base, name, alias)
                        {
                            aliases.insert(spelling, exact);
                        }
                    }
                }
                continue;
            }
            let mut body = code;
            if let Some(decl) = code
                .strip_prefix("async ")
                .unwrap_or(code)
                .strip_prefix("def ")
            {
                if decl.trim_start().starts_with("test") {
                    test_indent = Some(indent);
                    parameters = decl
                        .split_once('(')
                        .and_then(|(_, args)| args.split_once(')'))
                        .map_or("", |(args, _)| args);
                }
                body = decl.rsplit_once(':').map_or("", |(_, tail)| tail);
            }
            if body.starts_with('@') {
                continue;
            }
            for before in body
                .split_inclusive('(')
                .filter_map(|s| s.strip_suffix('('))
            {
                let call = before
                    .trim_end()
                    .rsplit(|c: char| c != '.' && c != '_' && !unicode_ident::is_xid_continue(c))
                    .next()
                    .unwrap_or("");
                let mut strength = match aliases.get(call) {
                    Some(true) => 3,
                    Some(false) => 2,
                    None if call.rsplit('.').next() == Some(self.name.as_str()) => 1,
                    _ => continue,
                };
                // A fixture argument can shadow an otherwise promising import.
                // Only demote it here. The lexical scope facts decide later.
                let root = call.split('.').next().unwrap_or("");
                if parameters
                    .split(',')
                    .take(MAX_LINKS)
                    .any(|arg| arg.trim_start().split([':', '=', ' ']).next() == Some(root))
                {
                    strength = 1;
                }
                best = best.max((strength, test_indent.is_some()));
            }
        }
        best
    }
}

// Within the same evidence tier alternate tests and ordinary callers. Keep
// only the best bounded set, including the bytes needed for later parsing.
struct Candidate {
    path: String,
    source: Source,
    strength: u8,
    test: bool,
    primary: bool,
    conventional: bool,
    turn: usize,
}

fn order(candidates: &mut [Candidate]) {
    candidates.sort_by(|a, b| {
        (Reverse((a.strength, a.primary, a.conventional)), &a.path)
            .cmp(&(Reverse((b.strength, b.primary, b.conventional)), &b.path))
    });
    // Alternate plausible imports together, keeping exact paths first
    // within each queue. A facade test can coexist with many direct callers.
    let mut counts = [[0usize; 2]; 3];
    for c in candidates.iter_mut() {
        let count = &mut counts[c.strength.min(2) as usize][c.test as usize];
        c.turn = *count;
        *count += 1;
    }
    candidates.sort_by_key(|c| (Reverse(c.strength.min(2)), c.turn, !c.test));
}

pub(super) struct Discovery {
    focus: Focus,
    locations: Vec<Location>,
    queue: VecDeque<(usize, usize)>,
    later: BinaryHeap<Reverse<(usize, usize, usize, usize)>>,
    spellings: Vec<BTreeSet<String>>,
    turns: Vec<[usize; 4]>,
}

impl Discovery {
    pub(super) fn plan(
        session: &mut Session,
        plan: &IntentPlan,
        leader: &Target,
        tokens: &BTreeSet<String>,
        audit: &mut Audit,
    ) -> Self {
        let focus = Focus::new(session, leader);
        let (cached, mut files): (Vec<_>, Vec<_>) = session
            .files
            .iter()
            .cloned()
            .partition(|p| session.modules.contains_key(p));
        let primary = |path: &str| plan.tests.iter().any(|(_, seed)| seed.path == path);
        // Path convention only buys an earlier read if the scan itself cuts off.
        files.sort_by_cached_key(|path| Reverse((primary(path), layout(path))));
        let mut candidates = Vec::new();
        let mut packages = Vec::new();
        let mut package_bytes = 0;
        let mut bytes = 0;
        let capacity = session.read_limit - session.read_bytes;
        let package = |path: &str| {
            path.strip_suffix("/__init__.py").is_some_and(|dir| {
                std::path::Path::new(leader.location.path.as_ref().unwrap()).starts_with(dir)
            })
        };
        let mut locations: Vec<_> = cached
            .iter()
            .map(|path| session.location_for_file(path))
            .collect();
        for path in files {
            if session.scan_remaining == Some(0) {
                audit.scan_complete = false;
                audit.reason("scan_byte_budget");
                break;
            }
            let source = match session.read_source(&path) {
                Ok(source) => source,
                Err(error) => {
                    audit.scan_complete = false;
                    if error.ends_with(": scan byte budget exhausted") {
                        audit.reason("scan_byte_budget");
                    } else {
                        audit.reason("unreadable_candidate_source");
                    }
                    // A smaller file may still fit.
                    continue;
                }
            };
            if let Err(reason) = session.observe(&path, &source.hash) {
                audit.scan_complete = false;
                audit.reason(reason);
                continue;
            }
            if !tokens.iter().any(|token| source.text.contains(token)) {
                // A module alias can need package initializers with no
                // matching token. Reuse them without admitting them as callers.
                if packages.len() < MAX_HOPS
                    && source.text.len() + package_bytes + bytes <= capacity
                    && package(&path)
                {
                    package_bytes += source.text.len();
                    packages.push((path, source));
                }
                continue;
            }
            if source.text.len() > capacity {
                audit.scan_complete = false;
                audit.reason("source_byte_budget");
                continue;
            }
            let (strength, test) =
                focus.rank(session, &session.location_for_file(&path), &source.text);
            bytes += source.text.len();
            while bytes + package_bytes > capacity && !packages.is_empty() {
                package_bytes -= packages.pop().unwrap().1.text.len();
            }
            candidates.push(Candidate {
                primary: primary(&path),
                conventional: layout(&path),
                path,
                source,
                strength,
                test,
                turn: 0,
            });
            if candidates.len() > MAX_MODULES || bytes > capacity {
                order(&mut candidates);
                while candidates.len() > MAX_MODULES || bytes > capacity {
                    audit.scan_complete = false;
                    audit.reason(if bytes > capacity {
                        "source_byte_budget"
                    } else {
                        "module_budget"
                    });
                    let dropped = candidates.pop().unwrap();
                    bytes -= dropped.source.text.len();
                    if packages.len() < MAX_HOPS
                        && package(&dropped.path)
                        && bytes + package_bytes + dropped.source.text.len() <= capacity
                    {
                        package_bytes += dropped.source.text.len();
                        packages.push((dropped.path, dropped.source));
                    }
                }
            }
        }
        order(&mut candidates);
        session.staged.extend(packages);
        for c in candidates {
            locations.push(session.location_for_file(&c.path));
            session.staged.insert(c.path, c.source);
        }
        Self {
            focus,
            queue: (0..locations.len()).map(|slot| (slot, 0)).collect(),
            turns: vec![[0; 4]; locations.len()],
            spellings: vec![BTreeSet::new(); locations.len()],
            locations,
            later: BinaryHeap::new(),
        }
    }

    // Share reference work across files, recycling the unused share of small
    // modules. Each index is charged exactly once, including non-calls.
    pub(super) fn next(
        &mut self,
        session: &mut Session,
        work: &mut usize,
        audit: &mut Audit,
    ) -> Option<(Location, Vec<usize>)> {
        while let Some((slot, start)) = self.queue.pop_front() {
            if *work == REFERENCE_WORK {
                audit.scan_complete = false;
                audit.reason("reference_work_budget");
                self.queue.clear();
                break;
            }
            let location = &self.locations[slot];
            if let Err(reason) = session.load(location) {
                audit.scan_complete = false;
                audit.reason(reason);
                continue;
            }
            let analysis = session.modules[&location.key()].analysis.as_ref().unwrap();
            if start == 0 {
                audit.omissions(analysis);
                self.spellings[slot] = self.focus.spellings(session, location, analysis);
            }
            let facts = &analysis.references.references;
            let share = ((REFERENCE_WORK - *work) / (self.queue.len() + 1)).max(1);
            let end = facts.len().min(start + share);
            *work += end - start;
            if end < facts.len() {
                self.queue.push_back((slot, end));
            }
            // Give each source a first chance to resolve a likely leader
            // edge while there is still room to load import dependencies.
            let mut first = [None; 2];
            for index in start..end {
                let r = &facts[index];
                if !r.call || r.parts.is_empty() {
                    continue;
                }
                let tier = if r.unresolved.is_some() || r.header {
                    3
                } else if self.spellings[slot].contains(&r.parts.join(".")) {
                    (!is_test(&analysis.definitions[r.owner])) as usize
                } else {
                    2
                };
                let turn = &mut self.turns[slot][tier];
                if tier < 2 && *turn == 0 {
                    first[tier] = Some(index);
                } else {
                    self.later.push(Reverse((tier, *turn, slot, index)));
                }
                *turn += 1;
            }
            if first.iter().any(Option::is_some) {
                return Some((location.clone(), first.into_iter().flatten().collect()));
            }
        }
        // Merge per-file queues in rounds, deferring uncertain calls and
        // headers until body calls have had access to the binding budget.
        let Reverse((_, _, slot, index)) = self.later.pop()?;
        Some((self.locations[slot].clone(), vec![index]))
    }
}

impl Focus {
    fn spellings(
        &self,
        session: &Session,
        location: &Location,
        analysis: &Analysis,
    ) -> BTreeSet<String> {
        let mut names = BTreeSet::new();
        if let Some(local) = self
            .qualified
            .strip_prefix(&format!("{}.", location.label()))
        {
            names.insert(local.to_owned());
        }
        for binding in analysis.bindings.scopes.get(&None).into_iter().flatten() {
            let Some(root) = &binding.name else { continue };
            let (base, item) = match &binding.kind {
                Kind::Module(module) => ("", module.as_str()),
                Kind::From { module, name } => (module.as_str(), name.as_str()),
                _ => continue,
            };
            if let Some((_, spelling)) = self.spelling(session, location, base, item, root) {
                names.insert(spelling);
                if names.len() == MAX_LINKS {
                    break;
                }
            }
        }
        names
    }
}
