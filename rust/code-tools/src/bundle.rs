//! Bounded evidence discovery. Found links never imply complete semantic closure.
use super::*;
use crate::{evidence::Unit, relations::Reference};
use std::collections::VecDeque;
#[path = "discovery.rs"]
mod discovery;
const MAX_RELATIONS: usize = 32;
const REFERENCE_WORK: usize = 8192;
const MAX_CANDIDATES: usize = 256;
const MAX_PEERS: usize = 8;
const MAX_DEPTH: usize = 2;
const SECONDARY_BYTES: usize = 4096;
pub(super) struct Expansion {
    pub selected_test: Option<SelectedTest>,
    pub units: Vec<Unit>,
    pub audit: Value,
}
#[derive(Default)]
struct Audit {
    intent: bool,
    found: usize,
    deferred: usize,
    clipped: usize,
    scan_complete: bool,
    reasons: BTreeMap<String, usize>,
}
impl Audit {
    fn reason(&mut self, reason: impl Into<String>) {
        *self.reasons.entry(reason.into()).or_default() += 1;
    }
    fn omissions(&mut self, analysis: &Analysis) {
        if !analysis.references.omitted.is_empty() {
            self.scan_complete = false;
            for (reason, count) in &analysis.references.omitted {
                *self.reasons.entry((*reason).into()).or_default() += count;
            }
        }
    }
}
fn definition<'a>(session: &'a Session, target: &Target) -> &'a crate::syntax::Definition {
    &session.modules[&target.location.key()]
        .analysis
        .as_ref()
        .unwrap()
        .definitions[target.index]
}
fn references(session: &Session, target: &Target) -> Vec<Reference> {
    session.modules[&target.location.key()]
        .analysis
        .as_ref()
        .unwrap()
        .references
        .references
        .iter()
        .filter(|r| r.owner == target.index)
        .cloned()
        .collect()
}
fn resolve_reference(
    session: &mut Session,
    location: &Location,
    reference: &Reference,
) -> std::result::Result<Outcome, String> {
    if let Some(reason) = reference.unresolved {
        return Err(reason.into());
    }
    let root = reference
        .parts
        .first()
        .ok_or("dynamic_receiver_or_expression")?;
    let analysis = session.modules[&location.key()].analysis.as_ref().unwrap();
    let binding = analysis.bindings.select(None, root);
    if reference.header {
        let before = analysis.bindings.select_before(
            None,
            root,
            analysis.definitions[reference.owner].start_line,
        );
        if !matches!((&before,&binding),(Selection::Known(old),Selection::Known(current)) if std::ptr::eq(*old,*current))
        {
            return Err("header_binding_missing_or_changed_later".into());
        }
    }
    match binding {
        Selection::Known(binding) => match &binding.kind {
            Kind::Module(module)
                if session
                    .top_modules(module.split('.').next().unwrap_or(""))
                    .is_empty() =>
            {
                return Err("external_module_not_followed".into())
            }
            Kind::From { module, .. }
                if !module.starts_with('.')
                    && session
                        .top_modules(module.split('.').next().unwrap_or(""))
                        .is_empty() =>
            {
                return Err("external_module_not_followed".into())
            }
            Kind::Unsupported(_) => return Err("data_or_unsupported_binding".into()),
            _ => (),
        },
        Selection::Uncertain(_) => return Err("uncertain_source_binding".into()),
        Selection::Missing => return Err("external_or_missing_name".into()),
    }
    let outcome = session.resolve(
        location.clone(),
        None,
        &reference.parts,
        Vec::new(),
        BTreeSet::new(),
        0,
    );
    if outcome.status == "resolved_static" {
        Ok(outcome)
    } else {
        Err(outcome.reason)
    }
}
fn anchor(
    session: &Session,
    location: &Location,
    reference: &Reference,
    label: &str,
) -> crate::evidence::Block {
    session.block(
        location.path.as_ref().unwrap(),
        session.modules[&location.key()].source.as_ref().unwrap(),
        reference.start,
        reference.end,
        label.into(),
        false,
    )
}
fn related_unit(
    session: &Session,
    from: &Target,
    to: &Target,
    outcome: &Outcome,
    reference: &Reference,
    kind: &str,
    status: &str,
) -> Unit {
    let mut unit = session.unit("", outcome);
    unit.label = format!(
        "relation={kind} status={status} from={} to={} runtime_verified=false\n",
        definition(session, from).qualname,
        definition(session, to).qualname
    );
    unit.blocks.push(anchor(
        session,
        &from.location,
        reference,
        "relation_anchor",
    ));
    unit
}
fn offer(unit: Unit, units: &mut Vec<Unit>, remaining: &mut usize, audit: &mut Audit) -> bool {
    if audit.found >= MAX_CANDIDATES {
        audit.deferred += 1;
        audit.reason("candidate_budget");
        return false;
    }
    audit.found += 1;
    if units.len() >= MAX_RELATIONS {
        audit.deferred += 1;
        audit.reason("relation_count_budget");
        return false;
    }
    let charged = if audit.intent {
        crate::evidence::secondary_fast(unit, *remaining)
    } else {
        crate::evidence::secondary(unit, *remaining)
    };
    if let Some((unit, cost)) = charged {
        audit.clipped += unit
            .blocks
            .iter()
            .filter(|b| b.omitted == Some("budget"))
            .count();
        *remaining -= cost;
        units.push(unit);
        true
    } else {
        audit.deferred += 1;
        audit.reason("related_evidence_budget");
        false
    }
}
fn is_test(definition: &crate::syntax::Definition) -> bool {
    // Convention evidence, not a claim that a particular runner collects it.
    definition.name.starts_with("test")
}
// Keep only bounded relationship facts until we know which caller deserves source.
struct ReverseLink {
    from: Target,
    to: Target,
    source_order: usize,
    links: Vec<Link>,
    reference: Reference,
    kind: &'static str,
}
impl ReverseLink {
    fn unit(&self, session: &Session) -> Unit {
        let caller = Outcome {
            targets: vec![self.from.clone()],
            links: self.links.clone(),
            ..Default::default()
        };
        let status = if self.kind == "test_candidate" {
            "dynamic_receiver_unresolved"
        } else {
            "static_source"
        };
        related_unit(
            session,
            &self.from,
            &self.to,
            &caller,
            &self.reference,
            self.kind,
            status,
        )
    }
}

// Keep each edge, binding and call site self-contained. Even an anchor
// can be the entire test when its definition fits on one physical line.
fn omit_paired_body(unit: &mut Unit, test: &crate::evidence::Block) {
    for block in &mut unit.blocks {
        if block.start == test.start
            && block.end == test.end
            && block.path == test.path
            && block.hash == test.hash
            && block.omitted.is_none()
        {
            block.source.clear();
            block.omitted = Some("paired_test");
        }
    }
}

/// Pick the best complete pair before any reverse edge spends the allowance.
/// A primary definition already paid for its source. Charge only new evidence
/// in that case, and retain the body in the combined unit on the same page.
fn select_test(
    session: &Session,
    plan: &IntentPlan,
    leader: &Target,
    pending: &mut Vec<ReverseLink>,
    units: &mut Vec<Unit>,
    remaining: &mut usize,
    audit: &mut Audit,
) -> Option<SelectedTest> {
    let mut ranked = Vec::new();
    for (i, link) in pending.iter().enumerate() {
        if link.kind != "test_reference" || link.to != *leader || link.reference.header {
            continue;
        }
        let d = definition(session, &link.from);
        if d.end_byte - d.start_byte > plan.max_bytes {
            audit.reason("test_page_budget");
            continue;
        }
        let path = link.from.location.path.as_ref().unwrap();
        let source = session.modules[path].source.as_ref().unwrap();
        let score = (plan.score)(d, &source.text[d.start_byte..d.end_byte]);
        ranked.push((std::cmp::Reverse(score), path.clone(), d.start_line, i));
    }
    ranked.sort();
    for (_, _, _, index) in ranked {
        if units.len() >= MAX_RELATIONS {
            break;
        }
        let mut unit = pending[index].unit(session);
        let body = &unit.blocks[0];
        let primary_index = plan.tests.iter().find_map(|(i, seed)| {
            (seed.path == body.path
                && seed.hash == body.hash
                && seed.start_line + 1 == body.first_line
                && seed.end_line == body.last_line)
                .then_some(*i)
        });
        // A primary window is also replaced by the full test, but its source
        // does not qualify for the already-paid definition allowance.
        let paid = primary_index.is_some_and(|i| plan.primary[i].blocks[0].definition);
        if primary_index.is_some() {
            unit.blocks[0].label.push_str(" primary=true");
        }
        if !crate::evidence::fits_fast(&[&plan.primary[0], &unit], plan.max_bytes) {
            audit.reason("test_page_budget");
            continue;
        }
        let paid = paid.then(|| unit.blocks.remove(0));
        let Some((mut unit, cost)) = crate::evidence::secondary_fast(unit, *remaining)
            .filter(|(u, _)| u.blocks.iter().all(|b| b.omitted.is_none()))
        else {
            audit.reason("test_support_budget");
            continue;
        };
        if let Some(body) = paid {
            unit.blocks.insert(0, body);
        }
        *remaining -= cost;
        audit.found += 1;
        units.push(unit);
        pending.remove(index);
        return Some(SelectedTest {
            related_index: units.len() - 1,
            primary_index,
        });
    }
    None
}

pub(super) fn expand(
    session: &mut Session,
    outcomes: &[Outcome],
    names: &[String],
    max_bytes: usize,
) -> Expansion {
    expand_bounded(session, outcomes, names, SECONDARY_BYTES.min(max_bytes / 3))
}
pub(super) fn expand_bounded(
    session: &mut Session,
    outcomes: &[Outcome],
    names: &[String],
    allowance: usize,
) -> Expansion {
    expand_sources(session, outcomes, names, allowance, None)
}
pub(super) fn expand_sources(
    session: &mut Session,
    outcomes: &[Outcome],
    names: &[String],
    allowance: usize,
    routing: Option<(&IntentPlan, Option<&Target>)>,
) -> Expansion {
    let intent = routing.is_some();
    let focus = routing.and_then(|(plan, leader)| leader.map(|target| (plan, target)));
    let seeds: BTreeSet<_> = outcomes
        .iter()
        .flat_map(|o| o.targets.iter().cloned())
        .collect();
    let mut queue: VecDeque<_> = seeds.iter().cloned().map(|t| (t, 0usize)).collect();
    let mut visited = BTreeSet::new();
    let mut edges = BTreeSet::new();
    let mut targets = seeds.clone();
    let mut units = Vec::new();
    let allowance = allowance.min(SECONDARY_BYTES);
    // Intent also needs callers. A fan-out of helpers must not consume
    // the whole byte allowance before reverse discovery gets a turn.
    let reserve = if intent { allowance / 2 } else { 0 };
    let mut remaining = allowance - reserve;
    let mut audit = Audit {
        intent,
        scan_complete: true,
        ..Default::default()
    };
    let mut work = 0usize;
    let mut peer_cache: BTreeMap<String, BTreeMap<String, BTreeMap<usize, Reference>>> =
        BTreeMap::new();
    let mut peer_roots = BTreeSet::new();
    if focus.is_some() {
        // Even a single conditional import can consume many binding links.
        session.link_limit = MAX_LINKS - MAX_HOPS;
    }
    'forward: while let Some((from, depth)) = queue.pop_front() {
        if !visited.insert(from.clone()) {
            continue;
        }
        if depth >= MAX_DEPTH {
            audit.reason("relation_hop_boundary");
            continue;
        }
        let facts = references(session, &from);
        let omitted = session.modules[&from.location.key()]
            .analysis
            .as_ref()
            .unwrap()
            .references
            .omitted
            .clone();
        for (reason, count) in omitted {
            *audit.reasons.entry(reason.into()).or_default() += count;
        }
        for reference in &facts {
            // A single resolution may still need several import hops. Leave
            // room for the reverse traversal before starting another one.
            if focus.is_some()
                && (work >= REFERENCE_WORK / 2
                    || audit.found >= MAX_CANDIDATES / 2
                    || (session.files.len() > MAX_MODULES
                        && session.modules.len() >= MAX_MODULES / 2)
                    || session.edges.len() >= session.link_limit)
            {
                audit.scan_complete = false;
                audit.reason("forward_discovery_reserve");
                break 'forward;
            }
            work += 1;
            if work > REFERENCE_WORK {
                audit.scan_complete = false;
                audit.reason("reference_work_budget");
                break;
            }
            if audit.found >= MAX_CANDIDATES {
                audit.deferred += 1;
                audit.reason("candidate_budget");
                break;
            }
            if reference.call {
                match resolve_reference(session, &from.location, reference) {
                    Ok(outcome) => {
                        for to in &outcome.targets {
                            if !edges.insert((from.clone(), to.clone(), "local_call")) {
                                continue;
                            }
                            let unit = related_unit(
                                session,
                                &from,
                                to,
                                &outcome,
                                reference,
                                if reference.header {
                                    "header_call"
                                } else {
                                    "local_call"
                                },
                                "static_source",
                            );
                            if offer(unit, &mut units, &mut remaining, &mut audit)
                                && targets.insert(to.clone())
                            {
                                queue.push_back((to.clone(), depth + 1));
                            }
                        }
                    }
                    Err(reason) => {
                        if intent
                            && (reason.ends_with("budget") || reason.ends_with("budget exhausted"))
                        {
                            audit.scan_complete = false;
                        }
                        audit.reason(reason);
                    }
                }
            }
            // Only unshadowed module data-name attribute references form peers.
            // Never unify self.attr or different runtime instances.
            if reference.unresolved.is_some() || reference.parts.len() < 2 {
                continue;
            }
            let root = &reference.parts[0];
            if !peer_roots.insert((from.clone(), root.clone())) {
                continue;
            }
            let module_key = from.location.key();
            if !peer_cache.contains_key(&module_key) {
                let module = session.modules[&module_key].analysis.as_ref().unwrap();
                let mut index: BTreeMap<String, BTreeMap<usize, Reference>> = BTreeMap::new();
                for peer in &module.references.references {
                    if peer.unresolved.is_none() && peer.parts.len() > 1 {
                        index
                            .entry(peer.parts[0].clone())
                            .or_default()
                            .entry(peer.owner)
                            .or_insert_with(|| peer.clone());
                    }
                }
                peer_cache.insert(module_key.clone(), index);
            }
            let module = session.modules[&module_key].analysis.as_ref().unwrap();
            if !matches!(
                module.bindings.select(None, root),
                Selection::Known(Binding {
                    kind: Kind::Unsupported("assignment_binding"),
                    ..
                })
            ) {
                continue;
            }
            let peers: BTreeMap<_, _> = peer_cache[&module_key]
                .get(root)
                .into_iter()
                .flatten()
                .filter(|(index, _)| **index != from.index)
                .map(|(i, r)| (*i, r.clone()))
                .collect();
            if peers.len() > MAX_PEERS {
                audit.deferred += peers.len();
                audit.reason("shared_binding_hub_clipped");
                continue;
            }
            for (index, peer) in peers {
                let to = Target {
                    location: from.location.clone(),
                    index,
                };
                if !edges.insert((from.clone(), to.clone(), "shared_binding")) {
                    continue;
                }
                let outcome = Outcome {
                    status: "candidate",
                    targets: vec![to.clone()],
                    ..Default::default()
                };
                let mut unit = related_unit(
                    session,
                    &from,
                    &to,
                    &outcome,
                    reference,
                    "shared_binding",
                    "source_name_only",
                );
                unit.blocks
                    .push(anchor(session, &to.location, &peer, "peer_anchor"));
                if offer(unit, &mut units, &mut remaining, &mut audit) && targets.insert(to.clone())
                {
                    queue.push_back((to, depth + 1));
                }
            }
        }
    }
    session.link_limit = MAX_LINKS;
    remaining += reserve;
    // Reverse discovery scans a lexical superset of known names, not an alias graph.
    // Even a completed scan never claims exhaustive Python callers/tests.
    let mut tokens: BTreeSet<String> = names
        .iter()
        .filter_map(|s| s.rsplit('.').next().map(str::to_owned))
        .collect();
    for target in &targets {
        let d = definition(session, target);
        tokens.insert(d.name.clone());
        if d.kind.ends_with("method") {
            if let Some(class) = d.qualname.rsplit_once('.') {
                tokens.insert(class.0.rsplit('.').next().unwrap_or("").into());
            }
        }
    }
    let mut pending = Vec::<ReverseLink>::new();
    let mut discovery = focus.map(|(plan, leader)| {
        discovery::Discovery::plan(session, plan, leader, &tokens, &mut audit)
    });
    let mut files = if discovery.is_none() {
        session.files.iter().cloned().collect::<VecDeque<_>>()
    } else {
        VecDeque::new()
    };
    'scan: loop {
        let (location, indices) = if let Some(scan) = &mut discovery {
            let Some(batch) = scan.next(session, &mut work, &mut audit) else {
                break;
            };
            batch
        } else {
            let Some(path) = files.pop_front() else { break };
            if audit.found + pending.len() >= MAX_CANDIDATES {
                audit.scan_complete = false;
                audit.reason("candidate_budget");
                break;
            }
            let location = session.location_for_file(&path);
            if !session.modules.contains_key(&location.key()) {
                let source = match session.read_source(&path) {
                    Ok(source) => source,
                    Err(error) => {
                        audit.scan_complete = false;
                        if session.scan_remaining == Some(0)
                            || error.ends_with(": scan byte budget exhausted")
                        {
                            audit.reason("scan_byte_budget");
                            break;
                        }
                        audit.reason("unreadable_candidate_source");
                        continue;
                    }
                };
                if let Err(reason) = session.observe(&path, &source.hash) {
                    audit.scan_complete = false;
                    audit.reason(reason);
                    break;
                }
                if session.scan_remaining.is_none() {
                    session.scan_bytes += source.text.len();
                }
                if session.scan_bytes > session.scan_limit {
                    audit.scan_complete = false;
                    audit.reason("scan_byte_budget");
                    break;
                }
                if !tokens.iter().any(|token| source.text.contains(token)) {
                    continue;
                }
                if let Err(reason) = session.insert(&location, source) {
                    audit.scan_complete = false;
                    audit.reason(reason);
                    break;
                }
            }
            if let Err(reason) = session.load(&location) {
                audit.scan_complete = false;
                audit.reason(reason);
                continue;
            }
            let analysis = session.modules[&location.key()].analysis.as_ref().unwrap();
            audit.omissions(analysis);
            (
                location,
                (0..analysis.references.references.len()).collect(),
            )
        };
        let key = location.key();
        for index in indices {
            if discovery.is_none() {
                work += 1;
                if work > REFERENCE_WORK {
                    audit.scan_complete = false;
                    audit.reason("reference_work_budget");
                    break 'scan;
                }
            }
            let reference = session.modules[&key]
                .analysis
                .as_ref()
                .unwrap()
                .references
                .references[index]
                .clone();
            if !reference.call || reference.parts.is_empty() {
                continue;
            }
            let from = Target {
                location: location.clone(),
                index: reference.owner,
            };
            // A shared binding can put a test in the forward traversal before
            // its direct call is considered. Only reopen static test edges.
            let targeted = targets.contains(&from);
            let test = is_test(definition(session, &from));
            if targeted && !(intent && test) {
                continue;
            }
            if !tokens.contains(reference.parts.last().unwrap()) {
                let module = session.modules[&key].analysis.as_ref().unwrap();
                if !matches!(
                    module.bindings.select(None, &reference.parts[0]),
                    Selection::Known(Binding { kind: Kind::From { name, .. }, .. })
                        if tokens.contains(name.rsplit('.').next().unwrap_or(""))
                ) {
                    continue;
                }
            }
            if reference.unresolved == Some("lexical_local_or_parameter")
                && (!test || reference.parts.len() < 2)
            {
                audit.reason("lexical_local_or_parameter");
                continue;
            }
            let outcome = resolve_reference(session, &location, &reference);
            let matched = outcome
                .as_ref()
                .ok()
                .and_then(|o| o.targets.iter().find(|t| targets.contains(*t)))
                .cloned();
            let (kind, links, candidates) = if let Some(to) = matched {
                if to == from {
                    continue;
                }
                (
                    if test {
                        "test_reference"
                    } else {
                        "local_caller"
                    },
                    outcome.unwrap().links,
                    vec![to],
                )
            } else if !targeted
                && test
                && matches!(
                    reference.unresolved,
                    Some("dynamic_receiver_or_expression" | "lexical_local_or_parameter")
                )
            {
                // A member spelling is a candidate anchor, never an exact binding.
                let terminal = reference.parts.last().unwrap();
                let candidates = targets
                    .iter()
                    .filter(|t| definition(session, t).name == *terminal)
                    .cloned()
                    .collect();
                ("test_candidate", Vec::new(), candidates)
            } else {
                if intent {
                    if let Err(reason) = outcome {
                        if reason.ends_with("budget") || reason.ends_with("budget exhausted") {
                            audit.scan_complete = false;
                        }
                        audit.reason(reason);
                    }
                }
                continue;
            };
            for to in candidates {
                if intent && audit.found + pending.len() >= MAX_CANDIDATES {
                    break;
                }
                if !edges.insert((from.clone(), to.clone(), kind)) {
                    // Prefer a body call over an earlier decorator or default.
                    if intent && kind == "test_reference" && !reference.header {
                        if let Some(old) = pending.iter_mut().find(|old| {
                            old.kind == kind
                                && old.from == from
                                && old.to == to
                                && old.reference.header
                        }) {
                            old.reference = reference.clone();
                            old.links = links.clone();
                        }
                    }
                    continue;
                }
                let link = ReverseLink {
                    from: from.clone(),
                    to,
                    source_order: index,
                    links: links.clone(),
                    reference: reference.clone(),
                    kind,
                };
                if intent {
                    pending.push(link);
                } else {
                    offer(link.unit(session), &mut units, &mut remaining, &mut audit);
                }
            }
            if audit.found + pending.len() >= MAX_CANDIDATES {
                audit.scan_complete = false;
                audit.reason("candidate_budget");
                break 'scan;
            }
        }
    }
    if discovery.is_some() && audit.scan_complete {
        // Scheduling does not change ordinary rendering on a complete scan.
        pending.sort_by(|a, b| {
            (&a.from.location.path, a.source_order).cmp(&(&b.from.location.path, b.source_order))
        });
    }
    let selected_test = match routing {
        Some((plan, Some(leader))) => select_test(
            session,
            plan,
            leader,
            &mut pending,
            &mut units,
            &mut remaining,
            &mut audit,
        ),
        _ => None,
    };
    if let Some(selected) = &selected_test {
        // Forward edges have already been charged. Keep that conservative
        // charge, but don't repeat the selected test through a peer edge.
        let (forward, pair) = units.split_at_mut(selected.related_index);
        for unit in forward {
            omit_paired_body(unit, &pair[0].blocks[0]);
        }
    }
    for link in pending {
        let mut unit = link.unit(session);
        if let Some(selected) = &selected_test {
            omit_paired_body(&mut unit, &units[selected.related_index].blocks[0]);
        }
        offer(unit, &mut units, &mut remaining, &mut audit);
    }
    Expansion {
        selected_test,
        units,
        audit: json!({"found":audit.found,"deferred":audit.deferred,"source_blocks_clipped":audit.clipped,"secondary_budget_bytes":allowance,"secondary_charged_bytes":allowance-remaining,"candidate_scan_complete":audit.scan_complete,"semantic_closure":false,"reverse_exhaustive":false,"reference_work":work.min(REFERENCE_WORK),"unresolved":audit.reasons}),
    }
}
