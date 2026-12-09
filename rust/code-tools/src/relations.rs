//! Syntactic references, not Python execution or runtime alias analysis.
use crate::syntax::Definition;
use std::collections::{BTreeMap, BTreeSet};
use tree_sitter::Node;

#[derive(Clone, Debug)]
pub struct Reference {
    pub owner: usize,
    pub parts: Vec<String>,
    pub call: bool,
    pub header: bool,
    pub start: usize,
    pub end: usize,
    pub unresolved: Option<&'static str>,
}
#[derive(Default)]
pub struct Facts {
    pub references: Vec<Reference>,
    pub omitted: BTreeMap<&'static str, usize>,
}
#[derive(Default)]
struct Frame {
    locals: BTreeSet<String>,
    globals: BTreeSet<String>,
    nonlocals: BTreeSet<String>,
    opaque: bool,
}
fn text<'a>(node: Node, source: &'a str) -> &'a str {
    &source[node.byte_range()]
}
fn targets(node: Node, source: &str, names: &mut BTreeSet<String>) {
    match node.kind() {
        "identifier" => {
            names.insert(text(node, source).into());
        }
        "pattern_list"
        | "tuple_pattern"
        | "list_pattern"
        | "tuple"
        | "list"
        | "as_pattern_target"
        | "list_splat_pattern"
        | "dictionary_splat_pattern" => {
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                targets(child, source, names);
            }
        }
        _ => (),
    }
}
fn parameters(node: Node, source: &str, names: &mut BTreeSet<String>) {
    match node.kind() {
        "identifier" => {
            names.insert(text(node, source).into());
        }
        "default_parameter" | "typed_default_parameter" => {
            if let Some(name) = node.child_by_field_name("name") {
                targets(name, source, names);
            }
        }
        "typed_parameter" | "list_splat_pattern" | "dictionary_splat_pattern" => {
            if let Some(name) = node.named_child(0) {
                targets(name, source, names);
            }
        }
        "parameters" | "lambda_parameters" => {
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                parameters(child, source, names);
            }
        }
        _ => (),
    }
}
fn locals(
    node: Node,
    source: &str,
    frame: &mut Frame,
    depth: usize,
    visited: &mut usize,
) -> Result<(), &'static str> {
    *visited += 1;
    if *visited > 100_000 || depth > 128 {
        return Err("reference_structure_limit");
    }
    let node = if node.kind() == "decorated_definition" {
        let mut cursor = node.walk();
        for child in node.named_children(&mut cursor) {
            if child.kind() == "decorator" {
                locals(child, source, frame, depth + 1, visited)?;
            }
        }
        node.child_by_field_name("definition")
            .ok_or("unresolved_definition")?
    } else {
        node
    };
    match node.kind() {
        "function_definition" | "class_definition" => {
            if let Some(name) = node.child_by_field_name("name") {
                targets(name, source, &mut frame.locals);
            }
            // Default/header walrus bindings execute in this outer scope.
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                if node.child_by_field_name("body").map(|body| body.id()) != Some(child.id()) {
                    locals(child, source, frame, depth + 1, visited)?;
                }
            }
            return Ok(());
        }
        "lambda" => return Ok(()),
        "global_statement" | "nonlocal_statement" => {
            let names = if node.kind() == "global_statement" {
                &mut frame.globals
            } else {
                &mut frame.nonlocals
            };
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                targets(child, source, names);
            }
            return Ok(());
        }
        "import_statement" | "import_from_statement" => {
            let mut cursor = node.walk();
            for item in node.children_by_field_name("name", &mut cursor) {
                let name = item.child_by_field_name("alias").unwrap_or(item);
                frame
                    .locals
                    .insert(text(name, source).split('.').next().unwrap_or("").into());
            }
            return Ok(());
        }
        "assignment" | "augmented_assignment" | "named_expression" | "for_statement" => {
            if let Some(left) = node
                .child_by_field_name("left")
                .or_else(|| node.child_by_field_name("name"))
            {
                targets(left, source, &mut frame.locals);
            }
        }
        "as_pattern" => {
            if let Some(alias) = node.child_by_field_name("alias") {
                targets(alias, source, &mut frame.locals);
            }
        }
        "delete_statement" => {
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                targets(child, source, &mut frame.locals);
            }
        }
        "match_statement" => frame.opaque = true,
        // Comprehension targets have their own scope; walrus captures are deliberately unsupported.
        "list_comprehension"
        | "set_comprehension"
        | "dictionary_comprehension"
        | "generator_expression" => {
            frame.opaque = true;
            return Ok(());
        }
        _ => (),
    }
    let mut cursor = node.walk();
    for child in node.named_children(&mut cursor) {
        locals(child, source, frame, depth + 1, visited)?;
    }
    Ok(())
}
fn chain(node: Node, source: &str) -> Option<Vec<String>> {
    match node.kind() {
        "identifier" => Some(vec![text(node, source).into()]),
        "attribute" => {
            let mut parts = chain(node.child_by_field_name("object")?, source)?;
            parts.push(text(node.child_by_field_name("attribute")?, source).into());
            Some(parts)
        }
        _ => None,
    }
}
struct Collector<'a> {
    source: &'a str,
    indexes: BTreeMap<(String, usize), usize>,
    frames: Vec<Frame>,
    class_frames: Vec<(usize, Frame)>,
    facts: Facts,
    visited: usize,
}
impl Collector<'_> {
    fn omitted(&mut self, reason: &'static str) {
        *self.facts.omitted.entry(reason).or_default() += 1;
    }
    fn origin(&self, root: &str, header: bool) -> Option<&'static str> {
        if header {
            if let Some((depth, frame)) = self.class_frames.last() {
                if *depth == self.frames.len()
                    && (frame.locals.contains(root)
                        || frame.globals.contains(root)
                        || frame.nonlocals.contains(root)
                        || frame.opaque)
                {
                    return Some("class_header_binding_not_followed");
                }
            }
        }
        for frame in self.frames.iter().rev() {
            if frame.globals.contains(root) {
                return Some("global_declaration_not_followed");
            }
            if frame.nonlocals.contains(root) {
                return Some("nonlocal_binding_not_followed");
            }
            if frame.locals.contains(root) {
                return Some("lexical_local_or_parameter");
            }
            if frame.opaque {
                return Some("unsupported_lexical_scope");
            }
        }
        if header && !self.frames.is_empty() {
            return Some("nested_header_runtime_scope_not_followed");
        }
        None
    }
    fn reference(&mut self, node: Node, owner: usize, call: bool, header: bool) {
        if self.facts.references.len() >= 8192 {
            self.omitted("reference_count_limit");
            return;
        }
        let (parts, unresolved) = match chain(node, self.source) {
            Some(parts) if parts.iter().map(String::len).sum::<usize>() <= 512 => {
                let unresolved = self.origin(&parts[0], header);
                (parts, unresolved)
            }
            _ => {
                let tail = node
                    .child_by_field_name("attribute")
                    .map(|n| text(n, self.source).to_owned());
                (
                    tail.into_iter().collect(),
                    Some("dynamic_receiver_or_expression"),
                )
            }
        };
        self.facts.references.push(Reference {
            owner,
            parts,
            call,
            header,
            start: node.start_position().row,
            end: node.end_position().row + usize::from(node.end_position().column > 0),
            unresolved,
        });
    }
    fn walk(
        &mut self,
        node: Node,
        qualifier: &str,
        owner: Option<usize>,
        header: bool,
        depth: usize,
    ) -> Result<(), &'static str> {
        self.visited += 1;
        if self.visited > 100_000 || depth > 128 {
            return Err("reference_structure_limit");
        }
        if node.kind() == "decorated_definition" {
            let definition = node
                .child_by_field_name("definition")
                .ok_or("unresolved_definition")?;
            let name = text(
                definition
                    .child_by_field_name("name")
                    .ok_or("unresolved_name")?,
                self.source,
            );
            let qualified = if qualifier.is_empty() {
                name.into()
            } else {
                format!("{qualifier}.{name}")
            };
            let index = *self
                .indexes
                .get(&(qualified, node.start_position().row))
                .ok_or("unresolved_definition")?;
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                if child.kind() == "decorator" {
                    self.walk(child, qualifier, Some(index), true, depth + 1)?;
                }
            }
            return self.definition(definition, node, qualifier, depth);
        }
        if matches!(node.kind(), "function_definition" | "class_definition") {
            return self.definition(node, node, qualifier, depth);
        }
        if matches!(
            node.kind(),
            "lambda"
                | "list_comprehension"
                | "set_comprehension"
                | "dictionary_comprehension"
                | "generator_expression"
        ) {
            self.omitted("unsupported_expression_scope");
            return Ok(());
        }
        if matches!(
            node.kind(),
            "import_statement" | "import_from_statement" | "type" | "type_parameter"
        ) {
            return Ok(());
        }
        if let Some(owner) = owner {
            if node.kind() == "call" {
                if let Some(function) = node.child_by_field_name("function") {
                    self.reference(function, owner, true, header);
                }
                if let Some(arguments) = node.child_by_field_name("arguments") {
                    self.walk(arguments, qualifier, Some(owner), header, depth + 1)?;
                }
                return Ok(());
            }
            if matches!(node.kind(), "identifier" | "attribute") {
                self.reference(node, owner, false, header);
                return Ok(());
            }
            if matches!(
                node.kind(),
                "assignment" | "augmented_assignment" | "named_expression"
            ) {
                if let Some(right) = node
                    .child_by_field_name("right")
                    .or_else(|| node.child_by_field_name("value"))
                {
                    self.walk(right, qualifier, Some(owner), header, depth + 1)?;
                }
                // Attribute/subscript LHS is a source reference, not a local name binding.
                if let Some(left) = node.child_by_field_name("left") {
                    if matches!(left.kind(), "attribute" | "subscript") {
                        self.walk(left, qualifier, Some(owner), header, depth + 1)?;
                    }
                }
                return Ok(());
            }
        }
        let mut cursor = node.walk();
        for child in node.named_children(&mut cursor) {
            self.walk(child, qualifier, owner, header, depth + 1)?;
        }
        Ok(())
    }
    fn definition(
        &mut self,
        node: Node,
        full: Node,
        qualifier: &str,
        depth: usize,
    ) -> Result<(), &'static str> {
        let name = text(
            node.child_by_field_name("name").ok_or("unresolved_name")?,
            self.source,
        );
        let qualified = if qualifier.is_empty() {
            name.into()
        } else {
            format!("{qualifier}.{name}")
        };
        let index = *self
            .indexes
            .get(&(qualified.clone(), full.start_position().row))
            .ok_or("unresolved_definition")?;
        let body = node.child_by_field_name("body").ok_or("unresolved_body")?;
        if node.kind() == "function_definition" {
            if let Some(params) = node.child_by_field_name("parameters") {
                let mut cursor = params.walk();
                for parameter in params.named_children(&mut cursor) {
                    if let Some(value) = parameter.child_by_field_name("value") {
                        self.walk(value, qualifier, Some(index), true, depth + 1)?;
                    }
                }
            }
            let mut frame = Frame::default();
            if let Some(params) = node.child_by_field_name("parameters") {
                parameters(params, self.source, &mut frame.locals);
            }
            locals(body, self.source, &mut frame, 0, &mut 0)?;
            self.frames.push(frame);
            self.walk(body, &qualified, Some(index), false, depth + 1)?;
            self.frames.pop();
        } else {
            // Class locals affect method headers, but are never method closures.
            let mut frame = Frame::default();
            locals(body, self.source, &mut frame, 0, &mut 0)?;
            self.class_frames.push((self.frames.len(), frame));
            self.walk(body, &qualified, None, false, depth + 1)?;
            self.class_frames.pop();
        }
        Ok(())
    }
}
pub fn analyze(
    root: Node,
    source: &str,
    definitions: &[Definition],
) -> Result<Facts, &'static str> {
    let indexes = definitions
        .iter()
        .enumerate()
        .map(|(i, d)| ((d.qualname.clone(), d.start_line), i))
        .collect();
    let mut collector = Collector {
        source,
        indexes,
        frames: Vec::new(),
        class_frames: Vec::new(),
        facts: Facts::default(),
        visited: 0,
    };
    collector.walk(root, "", None, false, 0)?;
    Ok(collector.facts)
}
