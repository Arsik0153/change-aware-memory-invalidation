//! Bounded, call-local source-name resolution. Never imports or executes Python.
use crate::{
    bindings::{Binding, Kind, Selection},
    syntax::{Analysis, Resolver},
    tools::line_ranges,
    workspace::{digest, Result, Source, Workspace},
};
use ignore::WalkBuilder;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

const MAX_MODULES: usize = 16;
const MAX_LINKS: usize = 16;
const MAX_HOPS: usize = 4;
const MAX_READ_BYTES: usize = 16 * 1024 * 1024;
const MAX_SCAN_BYTES: usize = 64 * 1024 * 1024;
const RULE: &str = "named-python/2-bundle";
#[path = "bundle.rs"]
mod bundle;
fn budget() -> usize {
    16000
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Args {
    names: Vec<String>,
    #[serde(default)]
    paths: Vec<String>,
    #[serde(default = "budget")]
    max_bytes: usize,
    cursor: Option<String>,
}
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
struct Location {
    root: String,
    parts: Vec<String>,
    path: Option<String>,
    package: bool,
}
impl Location {
    fn key(&self) -> String {
        self.path
            .clone()
            .unwrap_or_else(|| format!("namespace:{}:{}", self.root, self.parts.join(".")))
    }
    fn label(&self) -> String {
        self.parts.join(".")
    }
}
struct Module {
    source: Option<Source>,
    analysis: std::result::Result<Analysis, String>,
}
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
struct Target {
    location: Location,
    index: usize,
}
#[derive(Clone)]
struct Link {
    path: String,
    start: usize,
    end: usize,
    kind: &'static str,
}
#[derive(Default)]
struct Outcome {
    status: &'static str,
    reason: String,
    targets: Vec<Target>,
    links: Vec<Link>,
    locations: Vec<Location>,
}
impl Outcome {
    fn unresolved(reason: impl Into<String>) -> Self {
        Self {
            status: "unresolved",
            reason: reason.into(),
            ..Self::default()
        }
    }
    fn deferred(reason: impl Into<String>) -> Self {
        Self {
            status: "deferred",
            reason: reason.into(),
            ..Self::default()
        }
    }
}
struct Session<'a> {
    workspace: &'a Workspace,
    files: BTreeSet<String>,
    roots: Vec<String>,
    modules: BTreeMap<String, Module>,
    // Intent discovery can encounter a shortlisted caller as an import first.
    staged: BTreeMap<String, Source>,
    parser: Resolver,
    edges: BTreeSet<String>,
    link_limit: usize,
    observed: BTreeMap<String, String>,
    // Only intent can revalidate content that failed UTF-8/NUL checks.
    intent_rejected: Option<BTreeMap<String, String>>,
    read_bytes: usize,
    scan_bytes: usize,
    read_limit: usize,
    scan_limit: usize,
    scan_remaining: Option<usize>,
    drifted: bool,
}
fn identifier(s: &str) -> bool {
    let mut chars = s.chars();
    chars
        .next()
        .map(|c| c == '_' || unicode_ident::is_xid_start(c))
        .unwrap_or(false)
        && chars.all(|c| c == '_' || unicode_ident::is_xid_continue(c))
}
fn join_path(root: &str, parts: &[String]) -> String {
    let body = parts.join("/");
    if root.is_empty() {
        body
    } else {
        format!("{root}/{body}")
    }
}
fn declaration_candidate(text: &str, name: &str) -> bool {
    if (text.contains("\\\n") || text.contains("\\\r\n")) && text.contains(name) {
        return true;
    }
    text.lines().any(|line| {
        let mut line = line.trim_start();
        if let Some(rest) = line
            .strip_prefix("async")
            .filter(|r| r.starts_with(char::is_whitespace))
        {
            line = rest.trim_start();
        }
        ["def", "class"].iter().any(|keyword| {
            line.strip_prefix(keyword)
                .filter(|r| r.starts_with(char::is_whitespace))
                .map(|r| r.trim_start().starts_with(name))
                .unwrap_or(false)
        })
    })
}
impl<'a> Session<'a> {
    fn new(workspace: &'a Workspace, paths: &[String]) -> Result<Self> {
        let mut files = BTreeSet::new();
        let mut visited = 0;
        for entry in WalkBuilder::new(&workspace.root)
            .hidden(true)
            .parents(false)
            .git_global(false)
            .require_git(false)
            .follow_links(false)
            .filter_entry(|e| e.file_name() != ".git")
            .build()
        {
            let entry = entry.map_err(|e| e.to_string())?;
            if !entry.file_type().map(|f| f.is_file()).unwrap_or(false) {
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
                && !paths.iter().any(|p| {
                    p.is_empty() || path == *p || std::path::Path::new(&path).starts_with(p)
                })
            {
                continue;
            }
            visited += 1;
            if visited > 20000 {
                return Err("context discovery exceeds 20000 files; restrict paths".into());
            }
            if path.ends_with(".py") {
                files.insert(path);
            }
        }
        let mut roots = vec![String::new()];
        if files.iter().any(|p| p.starts_with("src/")) {
            roots.push("src".into());
        }
        Ok(Self {
            workspace,
            files,
            roots,
            modules: BTreeMap::new(),
            staged: BTreeMap::new(),
            parser: Resolver::default(),
            edges: BTreeSet::new(),
            link_limit: MAX_LINKS,
            observed: BTreeMap::new(),
            intent_rejected: None,
            read_bytes: 0,
            scan_bytes: 0,
            read_limit: MAX_READ_BYTES,
            scan_limit: MAX_SCAN_BYTES,
            scan_remaining: None,
            drifted: false,
        })
    }
    fn observe(&mut self, path: &str, hash: &str) -> Result<()> {
        if let Some(first) = self.observed.get(path) {
            if first != hash {
                self.drifted = true;
                return Err("source changed between context observations; retry".into());
            }
        } else {
            self.observed.insert(path.into(), hash.into());
        }
        Ok(())
    }
    fn validate(&self) -> Result<()> {
        if self.drifted {
            return Err("source changed between context observations; retry".into());
        }
        for (path, hash) in &self.observed {
            if self.workspace.read(path)?.hash != *hash {
                return Err("source changed while resolving context; retry".into());
            }
        }
        Ok(())
    }
    fn candidates(&self, root: &str, parts: &[String]) -> Vec<Location> {
        let base = join_path(root, parts);
        let file = format!("{base}.py");
        let init = format!("{base}/__init__.py");
        let mut found = Vec::new();
        if self.files.contains(&file) {
            found.push(Location {
                root: root.into(),
                parts: parts.to_vec(),
                path: Some(file),
                package: false,
            });
        }
        if self.files.contains(&init) {
            found.push(Location {
                root: root.into(),
                parts: parts.to_vec(),
                path: Some(init),
                package: true,
            });
        }
        let prefix = format!("{base}/");
        if found.is_empty()
            && self
                .files
                .range(prefix.clone()..)
                .next()
                .is_some_and(|p| p.starts_with(&prefix))
        {
            found.push(Location {
                root: root.into(),
                parts: parts.to_vec(),
                path: None,
                package: true,
            });
        }
        found
    }
    fn top_modules(&self, name: &str) -> Vec<Location> {
        self.roots
            .iter()
            .flat_map(|r| self.candidates(r, &[name.into()]))
            .collect()
    }
    fn read_source(&mut self, path: &str) -> Result<Source> {
        if let Some(remaining) = &mut self.scan_remaining {
            let before = *remaining;
            let source = if let Some(rejected) = &mut self.intent_rejected {
                let mut fingerprint = None;
                let source =
                    self.workspace
                        .read_observed(path, Some(&mut *remaining), &mut fingerprint);
                // Only completed reads have a content digest. An oversized
                // file or a scan-budget refusal must not trigger another read.
                if source.is_err() {
                    if let Some(hash) = fingerprint
                        .as_deref()
                        .and_then(|s| s.strip_prefix("content:"))
                    {
                        let first = rejected.entry(path.into()).or_insert_with(|| hash.into());
                        self.drifted |= first.as_str() != hash;
                    }
                }
                source
            } else {
                self.workspace.read_budgeted(path, remaining)
            };
            self.scan_bytes += before - *remaining;
            source
        } else {
            self.workspace.read(path)
        }
    }
    fn insert(&mut self, location: &Location, source: Source) -> std::result::Result<(), String> {
        self.observe(location.path.as_ref().unwrap(), &source.hash)?;
        if self.modules.contains_key(&location.key()) {
            return Ok(());
        }
        if self.modules.len() >= MAX_MODULES {
            return Err("module_budget".into());
        }
        if self.read_bytes + source.text.len() > self.read_limit {
            return Err("source_byte_budget".into());
        }
        self.read_bytes += source.text.len();
        let path = location.path.as_ref().unwrap();
        let analysis = self.parser.analyze(path, &source).map_err(str::to_owned);
        self.modules.insert(
            location.key(),
            Module {
                source: Some(source),
                analysis,
            },
        );
        Ok(())
    }
    fn load(&mut self, location: &Location) -> std::result::Result<(), String> {
        if !self.modules.contains_key(&location.key()) {
            if self.modules.len() >= MAX_MODULES {
                return Err("module_budget".into());
            }
            if let Some(path) = &location.path {
                if self
                    .staged
                    .get(path)
                    .is_some_and(|s| self.read_bytes + s.text.len() > self.read_limit)
                {
                    return Err("source_byte_budget".into());
                }
                let source = match self.staged.remove(path) {
                    Some(source) => source,
                    None => self.read_source(path)?,
                };
                self.insert(location, source)?;
            } else {
                self.modules.insert(
                    location.key(),
                    Module {
                        source: None,
                        analysis: Ok(Analysis {
                            definitions: Vec::new(),
                            bindings: Default::default(),
                            references: Default::default(),
                        }),
                    },
                );
            }
        }
        self.modules[&location.key()]
            .analysis
            .as_ref()
            .map(|_| ())
            .map_err(Clone::clone)
    }
    fn link(
        &mut self,
        location: &Location,
        binding: &Binding,
        kind: &'static str,
        links: &mut Vec<Link>,
    ) -> std::result::Result<(), String> {
        if let Some(path) = &location.path {
            let key = format!(
                "{path}:{}:{}:{:?}",
                binding.start_line, binding.end_line, binding.name
            );
            if !self.edges.contains(&key) && self.edges.len() >= self.link_limit {
                return Err("binding_budget".into());
            }
            self.edges.insert(key);
            links.push(Link {
                path: path.clone(),
                start: binding.start_line,
                end: binding.end_line,
                kind,
            });
        }
        Ok(())
    }
    fn relative(
        &self,
        location: &Location,
        module: &str,
    ) -> std::result::Result<Vec<String>, String> {
        let dots = module.bytes().take_while(|b| *b == b'.').count();
        if dots == 0 {
            return Ok(module.split('.').map(str::to_owned).collect());
        }
        let mut base = location.parts.clone();
        if !location.package {
            base.pop();
        }
        if dots > base.len() {
            return Err("relative_import_outside_source_root".into());
        }
        for _ in 1..dots {
            base.pop();
        }
        base.extend(
            module[dots..]
                .split('.')
                .filter(|s| !s.is_empty())
                .map(str::to_owned),
        );
        Ok(base)
    }
    fn by_qualified(
        &mut self,
        parts: &[String],
        links: Vec<Link>,
        visited: BTreeSet<String>,
        depth: usize,
    ) -> Outcome {
        if parts.is_empty() {
            return Outcome::unresolved("empty_module_reference");
        }
        let candidates = self.top_modules(&parts[0]);
        if candidates.len() != 1 {
            return Outcome {
                status: if candidates.is_empty() {
                    "unresolved"
                } else {
                    "ambiguous"
                },
                reason: if candidates.is_empty() {
                    "module_not_found_in_source_roots"
                } else {
                    "source_root_ambiguity"
                }
                .into(),
                locations: candidates,
                links,
                ..Default::default()
            };
        }
        self.resolve(
            candidates[0].clone(),
            None,
            &parts[1..],
            links,
            visited,
            depth,
        )
    }
    fn resolve(
        &mut self,
        location: Location,
        scope: Option<usize>,
        tail: &[String],
        mut links: Vec<Link>,
        mut visited: BTreeSet<String>,
        depth: usize,
    ) -> Outcome {
        if depth > MAX_HOPS {
            return Outcome {
                links,
                ..Outcome::deferred("resolution_hop_budget")
            };
        }
        if tail.is_empty() {
            return Outcome {
                links,
                locations: vec![location],
                ..Outcome::unresolved("name_is_a_module_not_a_definition")
            };
        }
        let cycle = format!("{}:{scope:?}:{}", location.key(), tail.join("."));
        if !visited.insert(cycle) {
            return Outcome {
                links,
                ..Outcome::unresolved("binding_cycle")
            };
        }
        if let Err(reason) = self.load(&location) {
            return Outcome {
                links,
                locations: vec![location],
                ..if reason.ends_with("budget") {
                    Outcome::deferred(reason)
                } else {
                    Outcome::unresolved(reason)
                }
            };
        }
        let selected = {
            let module = self.modules[&location.key()].analysis.as_ref().unwrap();
            match module.bindings.select(scope, &tail[0]) {
                Selection::Known(b) => Ok(Some(b.clone())),
                Selection::Missing => Ok(None),
                Selection::Uncertain(v) => Err(v.into_iter().cloned().collect::<Vec<_>>()),
            }
        };
        let binding = match selected {
            Err(candidates) => {
                let mut targets = Vec::new();
                for binding in &candidates {
                    if let Kind::Definition(index) = binding.kind {
                        targets.push(Target {
                            location: location.clone(),
                            index,
                        });
                    }
                    if let Err(reason) =
                        self.link(&location, binding, "uncertain_binding", &mut links)
                    {
                        return Outcome {
                            links,
                            targets,
                            ..Outcome::deferred(reason)
                        };
                    }
                }
                return Outcome {
                    status: "ambiguous",
                    reason: "conditional_or_namespace_write_after_binding".into(),
                    targets,
                    links,
                    ..Default::default()
                };
            }
            Ok(None) => {
                let analysis = self.modules[&location.key()].analysis.as_ref().unwrap();
                if scope.is_some() {
                    return Outcome {
                        links,
                        locations: vec![location.clone()],
                        ..Outcome::unresolved(
                            if analysis.bindings.inherited.contains(&scope.unwrap()) {
                                "inherited_member_not_resolved"
                            } else {
                                "member_not_declared"
                            },
                        )
                    };
                }
                if location.package {
                    let mut parts = location.parts.clone();
                    parts.push(tail[0].clone());
                    let candidates = self.candidates(&location.root, &parts);
                    if candidates.len() == 1 {
                        return self.resolve(
                            candidates[0].clone(),
                            None,
                            &tail[1..],
                            links,
                            visited,
                            depth + 1,
                        );
                    }
                    if candidates.len() > 1 {
                        return Outcome {
                            status: "ambiguous",
                            reason: "module_file_package_ambiguity".into(),
                            locations: candidates,
                            links,
                            ..Default::default()
                        };
                    }
                }
                if !matches!(
                    self.modules[&location.key()]
                        .analysis
                        .as_ref()
                        .unwrap()
                        .bindings
                        .select(None, "__getattr__"),
                    Selection::Missing
                ) {
                    return Outcome {
                        links,
                        locations: vec![location],
                        ..Outcome::unresolved("dynamic_export_not_resolved")
                    };
                }
                return Outcome {
                    links,
                    locations: vec![location],
                    ..Outcome::unresolved("name_not_declared")
                };
            }
            Ok(Some(binding)) => binding,
        };
        match &binding.kind {
            Kind::Definition(index) => {
                let definition = &self.modules[&location.key()]
                    .analysis
                    .as_ref()
                    .unwrap()
                    .definitions[*index];
                if tail.len() == 1 {
                    return Outcome {
                        status: "resolved_static",
                        targets: vec![Target {
                            location,
                            index: *index,
                        }],
                        links,
                        ..Default::default()
                    };
                }
                if definition.kind != "class" {
                    return Outcome {
                        links,
                        targets: vec![Target {
                            location,
                            index: *index,
                        }],
                        ..Outcome::unresolved("member_of_non_class_not_resolved")
                    };
                }
                if let Err(reason) = self.link(&location, &binding, "class_namespace", &mut links) {
                    return Outcome {
                        links,
                        ..Outcome::deferred(reason)
                    };
                }
                self.resolve(
                    location,
                    Some(*index),
                    &tail[1..],
                    links,
                    visited,
                    depth + 1,
                )
            }
            Kind::Unsupported(reason) => {
                if let Err(reason) =
                    self.link(&location, &binding, "unsupported_binding", &mut links)
                {
                    return Outcome {
                        links,
                        ..Outcome::deferred(reason)
                    };
                }
                Outcome {
                    links,
                    locations: vec![location],
                    ..Outcome::unresolved(*reason)
                }
            }
            Kind::Module(module) => {
                if let Err(reason) = self.link(&location, &binding, "module_import", &mut links) {
                    return Outcome {
                        links,
                        ..Outcome::deferred(reason)
                    };
                }
                let mut parts: Vec<String> = module.split('.').map(str::to_owned).collect();
                parts.extend_from_slice(&tail[1..]);
                self.by_qualified(&parts, links, visited, depth + 1)
            }
            Kind::From { module, name } => {
                if let Err(reason) = self.link(&location, &binding, "from_import", &mut links) {
                    return Outcome {
                        links,
                        ..Outcome::deferred(reason)
                    };
                }
                let base = match self.relative(&location, module) {
                    Ok(b) => b,
                    Err(reason) => {
                        return Outcome {
                            links,
                            ..Outcome::unresolved(reason)
                        }
                    }
                };
                if base.is_empty() {
                    return Outcome {
                        links,
                        ..Outcome::unresolved("import_outside_source_root")
                    };
                }
                let modules = if module.starts_with('.') {
                    self.candidates(&location.root, &base)
                } else {
                    // Resolve an absolute first-party module path without importing it.
                    let mut current = self.top_modules(&base[0]);
                    for component in &base[1..] {
                        current = current
                            .into_iter()
                            .filter(|l| l.package)
                            .flat_map(|l| {
                                let mut p = l.parts.clone();
                                p.push(component.clone());
                                self.candidates(&l.root, &p)
                            })
                            .collect();
                    }
                    current
                };
                if modules.len() != 1 {
                    return Outcome {
                        status: if modules.is_empty() {
                            "unresolved"
                        } else {
                            "ambiguous"
                        },
                        reason: "import_module_missing_or_ambiguous".into(),
                        locations: modules,
                        links,
                        ..Default::default()
                    };
                }
                let target = modules[0].clone();
                // from . import submodule: the exact child module avoids a self-alias cycle.
                if module.chars().all(|c| c == '.') && target.key() == location.key() {
                    let mut p = target.parts.clone();
                    p.extend(name.split('.').map(str::to_owned));
                    let children = self.candidates(&target.root, &p);
                    if children.len() == 1 {
                        return self.resolve(
                            children[0].clone(),
                            None,
                            &tail[1..],
                            links,
                            visited,
                            depth + 1,
                        );
                    }
                }
                let mut next: Vec<_> = name.split('.').map(str::to_owned).collect();
                next.extend_from_slice(&tail[1..]);
                self.resolve(target, None, &next, links, visited, depth + 1)
            }
        }
    }
    fn location_for_file(&self, path: &str) -> Location {
        let root = if path.starts_with("src/") && self.roots.iter().any(|r| r == "src") {
            "src"
        } else {
            ""
        };
        let relative = if root.is_empty() { path } else { &path[4..] };
        let mut parts: Vec<String> = relative
            .trim_end_matches(".py")
            .split('/')
            .map(str::to_owned)
            .collect();
        let package = parts.last().map(|p| p == "__init__").unwrap_or(false);
        if package {
            parts.pop();
        }
        Location {
            root: root.into(),
            parts,
            path: Some(path.into()),
            package,
        }
    }
    fn bare(&mut self, parts: &[String]) -> Outcome {
        let mut outcomes = Vec::new();
        let mut incomplete = false;
        let files: Vec<_> = self.files.iter().cloned().collect();
        for path in files {
            let location = self.location_for_file(&path);
            if !self.modules.contains_key(&location.key()) {
                let source = match self.read_source(&path) {
                    Ok(s) => s,
                    Err(error) => {
                        incomplete = true;
                        if self.scan_remaining == Some(0)
                            || error.ends_with(": scan byte budget exhausted")
                        {
                            break;
                        }
                        continue;
                    }
                };
                if self.scan_remaining.is_none() {
                    self.scan_bytes += source.text.len();
                }
                if self.observe(&path, &source.hash).is_err() {
                    incomplete = true;
                    break;
                }
                if self.scan_bytes > self.scan_limit {
                    incomplete = true;
                    break;
                }
                if !declaration_candidate(&source.text, &parts[0]) {
                    continue;
                }
                if self.insert(&location, source).is_err() {
                    incomplete = true;
                    break;
                }
            }
            let relevant = self.modules[&location.key()]
                .analysis
                .as_ref()
                .map(|a| {
                    a.definitions.iter().any(|d| {
                        d.qualname == parts.join(".") || (parts.len() == 1 && d.name == parts[0])
                    })
                })
                .unwrap_or(true);
            if !relevant {
                continue;
            }
            let outcome = self.resolve(location, None, parts, Vec::new(), BTreeSet::new(), 0);
            outcomes.push(outcome);
        }
        let mut targets: BTreeSet<_> = outcomes
            .iter()
            .flat_map(|o| o.targets.iter().cloned())
            .collect();
        let links = outcomes
            .iter()
            .flat_map(|o| o.links.iter().cloned())
            .collect();
        if incomplete {
            return Outcome {
                status: if targets.is_empty() {
                    "deferred"
                } else {
                    "candidate"
                },
                reason: "bare_search_budget_or_unreadable_source".into(),
                targets: targets.into_iter().collect(),
                links,
                ..Default::default()
            };
        }
        if outcomes.len() == 1 {
            return outcomes.pop().unwrap();
        }
        if !targets.is_empty() {
            return Outcome {
                status: "ambiguous",
                reason: "multiple_source_definitions".into(),
                targets: std::mem::take(&mut targets).into_iter().collect(),
                links,
                ..Default::default()
            };
        }
        Outcome::unresolved("bare_definition_not_found")
    }
    fn lookup(&mut self, name: &str) -> Outcome {
        let parts: Vec<_> = name.split('.').map(str::to_owned).collect();
        if parts.len() > 1 && !self.top_modules(&parts[0]).is_empty() {
            self.by_qualified(&parts, Vec::new(), BTreeSet::new(), 0)
        } else {
            self.bare(&parts)
        }
    }
    fn unit(&self, name: &str, outcome: &Outcome) -> crate::evidence::Unit {
        let mut unit = crate::evidence::Unit {
            label: format!(
                "requested={name} status={}{}\n",
                outcome.status,
                if outcome.reason.is_empty() {
                    String::new()
                } else {
                    format!(" reason={}", outcome.reason)
                }
            ),
            blocks: Vec::new(),
        };
        for location in &outcome.locations {
            unit.label.push_str(&format!(
                "module={} path={} source_root={}\n",
                location.label(),
                json!(location.path),
                json!(location.root)
            ));
        }
        for target in &outcome.targets {
            let module = &self.modules[&target.location.key()];
            let source = module.source.as_ref().unwrap();
            let definition = &module.analysis.as_ref().unwrap().definitions[target.index];
            unit.blocks.push(self.block(
                target.location.path.as_ref().unwrap(),
                source,
                definition.start_line,
                definition.end_line,
                format!(
                    "definition={} kind={} language=python",
                    definition.qualname, definition.kind
                ),
                true,
            ));
        }
        for link in &outcome.links {
            if let Some(source) = self.modules.get(&link.path).and_then(|m| m.source.as_ref()) {
                unit.blocks.push(self.block(
                    &link.path,
                    source,
                    link.start,
                    link.end,
                    format!("binding={}", link.kind),
                    false,
                ));
            }
        }
        unit
    }
    fn block(
        &self,
        path: &str,
        source: &Source,
        start: usize,
        end: usize,
        label: String,
        definition: bool,
    ) -> crate::evidence::Block {
        let lines = line_ranges(&source.text);
        let start = start.min(lines.len());
        let end = end.min(lines.len()).max(start);
        let first = lines.get(start).map(|p| p.0).unwrap_or(source.text.len());
        let last = if end > start { lines[end - 1].1 } else { first };
        crate::evidence::Block {
            path: path.into(),
            hash: source.hash.clone(),
            start: first,
            end: last,
            first_line: if lines.is_empty() { 0 } else { start + 1 },
            last_line: end,
            file_lines: lines.len(),
            whole_file: first == 0 && last == source.text.len(),
            eof: last == source.text.len(),
            label,
            definition,
            source: source.text[first..last].into(),
            omitted: None,
        }
    }
}
pub(crate) struct Collected {
    pub seeds: Vec<crate::evidence::Unit>,
    pub related: Vec<crate::evidence::Unit>,
    pub observed: BTreeMap<String, Option<String>>,
    pub identity: String,
    pub context: Value,
    pub read_bytes: usize,
    pub scan_bytes: usize,
}
pub fn run(workspace: &Workspace, args: Value) -> Result<Value> {
    let mut key_args = args.clone();
    key_args
        .as_object_mut()
        .ok_or("arguments must be object")?
        .remove("cursor");
    let a: Args = serde_json::from_value(args).map_err(|e| e.to_string())?;
    let collected = collect(workspace, &a.names, &a.paths, a.max_bytes)?;
    let key=digest(format!("{}:{RULE}:{MAX_MODULES}:{MAX_LINKS}:{MAX_HOPS}:{MAX_READ_BYTES}:{MAX_SCAN_BYTES}:{key_args}",env!("CARGO_PKG_VERSION")).as_bytes());
    let mut units = collected.seeds;
    units.extend(collected.related);
    let mut result = crate::evidence::page(
        &units,
        a.cursor.as_deref(),
        a.max_bytes,
        &key,
        &collected.identity,
    )?;
    result["context"] = collected.context;
    Ok(result)
}
pub(crate) fn collect(
    workspace: &Workspace,
    names: &[String],
    paths: &[String],
    max_bytes: usize,
) -> Result<Collected> {
    collect_inner(
        workspace,
        names,
        paths,
        max_bytes,
        MAX_READ_BYTES,
        MAX_SCAN_BYTES,
        false,
        None,
    )
}
#[cfg(test)]
pub(crate) fn collect_with_limits(
    workspace: &Workspace,
    names: &[String],
    paths: &[String],
    max_bytes: usize,
    read_limit: usize,
    scan_limit: usize,
) -> Result<Collected> {
    collect_inner(
        workspace, names, paths, max_bytes, read_limit, scan_limit, true, None,
    )
}
pub(crate) fn collect_with_related_limit(
    workspace: &Workspace,
    names: &[String],
    paths: &[String],
    max_bytes: usize,
    read_limit: usize,
    scan_limit: usize,
    related_limit: usize,
) -> Result<Collected> {
    collect_inner(
        workspace,
        names,
        paths,
        max_bytes,
        read_limit,
        scan_limit,
        true,
        Some(related_limit),
    )
}
fn collect_inner(
    workspace: &Workspace,
    names: &[String],
    paths: &[String],
    max_bytes: usize,
    read_limit: usize,
    scan_limit: usize,
    strict_scan: bool,
    related_limit: Option<usize>,
) -> Result<Collected> {
    if names.is_empty() || names.len() > 8 {
        return Err("names must contain 1..8 Python source names".into());
    }
    for name in names {
        if name.len() > 256 || name.split('.').count() > 16 || !name.split('.').all(identifier) {
            return Err(format!("invalid Python source name: {name}"));
        }
    }
    if !(512..=131072).contains(&max_bytes) {
        return Err("max_bytes must be 512..131072".into());
    }
    let paths = paths
        .iter()
        .map(|p| workspace.normalize(p, true))
        .collect::<Result<Vec<_>>>()?;
    for path in &paths {
        workspace.check_search_path(path)?;
    }
    workspace.check_root()?;
    let mut session = Session::new(workspace, &paths)?;
    session.read_limit = read_limit.min(MAX_READ_BYTES);
    session.scan_limit = scan_limit.min(MAX_SCAN_BYTES);
    if strict_scan {
        session.scan_remaining = Some(session.scan_limit);
    }
    let mut outcomes = Vec::new();
    let mut statuses = BTreeMap::new();
    // Secondary discovery must not consume resources before any requested seed.
    for name in names {
        let outcome = session.lookup(name);
        *statuses.entry(outcome.status).or_insert(0usize) += 1;
        outcomes.push(outcome);
    }
    let seeds: Vec<_> = names
        .iter()
        .zip(&outcomes)
        .map(|(name, outcome)| session.unit(name, outcome))
        .collect();
    let related = match related_limit {
        None => bundle::expand(&mut session, &outcomes, names, max_bytes),
        Some(allowance) if allowance < 512 => bundle::Expansion {
            selected_test: None,
            units: Vec::new(),
            audit: json!({"found":0,"deferred":0,"source_blocks_clipped":0,"candidate_scan_complete":false,"semantic_closure":false,"reverse_exhaustive":false,"unresolved":{"related_evidence_budget":1}}),
        },
        Some(allowance) => bundle::expand_bounded(&mut session, &outcomes, names, allowance),
    };
    // Static routes depend on several files. Revalidate the observed readset.
    session.validate()?;
    let source_identity = digest(format!("{:?}:{:?}", session.files, session.observed).as_bytes());
    Ok(Collected {
        seeds,
        related: related.units,
        observed: session
            .observed
            .iter()
            .map(|(p, h)| (p.clone(), Some(h.clone())))
            .collect(),
        identity: source_identity,
        read_bytes: session.read_bytes,
        scan_bytes: session.scan_bytes,
        context: json!({"requested_names":names.len(),"statuses":statuses,"source_roots":session.roots.iter().map(|r|if r.is_empty(){"."}else{r}).collect::<Vec<_>>(),"loaded_modules":session.modules.len(),"followed_bindings":session.edges.len(),"runtime_verified":false,"relations":related.audit}),
    })
}

#[cfg(test)]
mod readset_tests {
    use super::*;
    #[test]
    fn negative_scan_then_changed_secondary_read_cannot_replace_first_hash() {
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("api.py");
        let original = "def before(): return 1\n";
        std::fs::write(&path, original).unwrap();
        let workspace = Workspace::new(d.path()).unwrap();
        let mut session = Session::new(&workspace, &[]).unwrap();
        assert_eq!(session.lookup("afterx").status, "unresolved");
        let first = session.observed["api.py"].clone();
        std::fs::write(&path, "def afterx(): return 1\n").unwrap();
        session.lookup("afterx");
        assert_eq!(session.observed["api.py"], first);
        assert!(session.validate().is_err());
        std::fs::write(&path, original).unwrap();
        assert!(session.validate().is_err());
    }
}

/// Intent already located these declarations. Never guess public names.
#[derive(Clone, Debug)]
pub(crate) struct PhysicalSeed {
    pub path: String,
    pub hash: String,
    pub qualname: String,
    pub start_line: usize,
    pub signature_end: usize,
    pub end_line: usize,
}
pub(crate) struct IntentPlan<'a> {
    pub first_is_leader: bool,
    pub primary: &'a [crate::evidence::Unit],
    pub tests: &'a [(usize, PhysicalSeed)],
    pub max_bytes: usize,
    pub score: &'a dyn Fn(&crate::syntax::Definition, &str) -> u64,
}
pub(crate) struct SelectedTest {
    pub related_index: usize,
    pub primary_index: Option<usize>,
}
pub(crate) struct PhysicalRelated {
    pub selected_test: Option<SelectedTest>,
    pub units: Vec<crate::evidence::Unit>,
    pub observed: BTreeMap<String, Option<String>>,
    pub identity: String,
    pub read_bytes: usize,
    pub scan_bytes: usize,
    pub audit: Value,
}
pub(crate) fn related_from_physical(
    workspace: &Workspace,
    paths: &[String],
    seeds: &[PhysicalSeed],
    parser: Resolver,
    plan: IntentPlan,
    allowance: usize,
    read_limit: usize,
    scan_limit: usize,
) -> Result<PhysicalRelated> {
    let mut session = Session::new(workspace, paths)?;
    session.parser = parser;
    session.read_limit = read_limit.min(MAX_READ_BYTES);
    session.scan_limit = scan_limit.min(MAX_SCAN_BYTES);
    session.scan_remaining = Some(session.scan_limit);
    session.intent_rejected = Some(BTreeMap::new());
    let mut outcomes = Vec::new();
    let mut names = Vec::new();
    let mut deferred = 0;
    let mut leader = None;
    // Existing module/scan/parse caps apply; many matched declarations share one module.
    for (position, seed) in seeds.iter().enumerate() {
        let location = session.location_for_file(&seed.path);
        if !session.modules.contains_key(&location.key()) {
            let source = match session.read_source(&seed.path) {
                Ok(source) => source,
                Err(error) if error.ends_with(": scan byte budget exhausted") => {
                    deferred += 1;
                    continue;
                }
                Err(error) => {
                    return Err(format!("intent seed changed or became unreadable: {error}"))
                }
            };
            if source.hash != seed.hash {
                return Err(
                    "source changed between intent declaration and references; retry".into(),
                );
            }
            if session.insert(&location, source).is_err() {
                deferred += 1;
                continue;
            }
        }
        let module = &session.modules[&location.key()];
        if module.source.as_ref().map(|s| &s.hash) != Some(&seed.hash) {
            return Err("source changed between intent declarations; retry".into());
        }
        let analysis = match &module.analysis {
            Ok(analysis) => analysis,
            Err(_) => {
                deferred += 1;
                continue;
            }
        };
        let Some(index) = analysis.definitions.iter().position(|d| {
            d.qualname == seed.qualname
                && d.start_line == seed.start_line
                && d.signature_end == seed.signature_end
                && d.end_line == seed.end_line
        }) else {
            return Err("intent declaration analysis changed; retry".into());
        };
        let target = Target { location, index };
        if position == 0 && plan.first_is_leader {
            leader = Some(target.clone());
        }
        names.push(seed.qualname.clone());
        outcomes.push(Outcome {
            status: "resolved_static",
            targets: vec![target],
            ..Default::default()
        });
    }
    let expansion = if outcomes.is_empty() {
        bundle::Expansion {
            selected_test: None,
            units: Vec::new(),
            audit: json!({"found":0,"deferred":0,"source_blocks_clipped":0,"secondary_charged_bytes":0,"candidate_scan_complete":false,"semantic_closure":false,"reverse_exhaustive":false,"unresolved":{"seed_budget_or_parse":1}}),
        }
    } else {
        bundle::expand_sources(
            &mut session,
            &outcomes,
            &names,
            allowance,
            Some((&plan, leader.as_ref())),
        )
    };
    session.validate()?;
    let identity = digest(
        format!(
            "intent-discovery/8:{:?}:{:?}:{seeds:?}:{:?}:{}:{}",
            session.files, session.observed, plan.tests, plan.first_is_leader, expansion.audit
        )
        .as_bytes(),
    );
    // Keep the existing identity for files already seen by the lexical
    // scan. Its Snapshot merges these hashes and revalidates excluded bodies
    // before issuing or accepting a cursor, including reverse-only reads.
    for (path, hash) in session.intent_rejected.take().unwrap_or_default() {
        session.observe(&path, &hash)?;
    }
    let mut audit = expansion.audit;
    audit["seed_deferred"] = json!(deferred);
    if deferred > 0 {
        audit["candidate_scan_complete"] = json!(false);
    }
    Ok(PhysicalRelated {
        selected_test: expansion.selected_test,
        units: expansion.units,
        observed: session
            .observed
            .into_iter()
            .map(|(p, h)| (p, Some(h)))
            .collect(),
        identity,
        read_bytes: session.read_bytes,
        scan_bytes: session.scan_bytes,
        audit,
    })
}
