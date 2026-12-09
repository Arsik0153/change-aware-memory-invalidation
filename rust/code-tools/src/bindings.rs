//! Ordered source bindings for modules and class bodies. No Python execution.
use crate::syntax::Definition;
use std::collections::{BTreeMap, BTreeSet};
use tree_sitter::Node;

#[derive(Clone, Debug)]
pub enum Kind {
    Definition(usize),
    From { module: String, name: String },
    Module(String),
    Unsupported(&'static str),
}
#[derive(Clone, Debug)]
pub struct Binding {
    pub name: Option<String>,
    pub kind: Kind,
    pub conditional: bool,
    pub start_line: usize,
    pub end_line: usize,
}
#[derive(Default)]
pub struct Table {
    // None is module scope; each class uses its unique definition index.
    pub scopes: BTreeMap<Option<usize>, Vec<Binding>>,
    pub inherited: BTreeSet<usize>,
}
pub enum Selection<'a> {
    Known(&'a Binding),
    Uncertain(Vec<&'a Binding>),
    Missing,
}
impl Table {
    pub fn select(&self, scope: Option<usize>, name: &str) -> Selection<'_> {
        self.select_before(scope, name, usize::MAX)
    }
    pub fn select_before(&self, scope: Option<usize>, name: &str, before: usize) -> Selection<'_> {
        let mut selected = Selection::Missing;
        for binding in self.scopes.get(&scope).into_iter().flatten() {
            if binding.start_line >= before {
                continue;
            }
            if binding.name.as_deref().map(|n| n != name).unwrap_or(false) {
                continue;
            }
            if binding.name.is_none() || binding.conditional {
                let mut candidates = match selected {
                    Selection::Known(old) => vec![old],
                    Selection::Uncertain(old) => old,
                    Selection::Missing => Vec::new(),
                };
                candidates.push(binding);
                selected = Selection::Uncertain(candidates);
            } else {
                selected = Selection::Known(binding);
            }
        }
        selected
    }
}
fn spelling(node: Node, text: &str) -> String {
    text[node.byte_range()].to_owned()
}
fn join(scope: &str, name: &str) -> String {
    if scope.is_empty() {
        name.into()
    } else {
        format!("{scope}.{name}")
    }
}
fn named_targets(node: Node, text: &str, out: &mut Vec<String>) {
    match node.kind() {
        "identifier" => out.push(spelling(node, text)),
        "expression_list" | "pattern_list" | "tuple_pattern" | "list_pattern" | "tuple"
        | "list" | "as_pattern_target" => {
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                named_targets(child, text, out);
            }
        }
        // Attribute/subscript writes do not bind a local identifier.
        _ => (),
    }
}
fn root_identifier(node: Node, text: &str) -> Option<String> {
    match node.kind() {
        "identifier" => Some(spelling(node, text)),
        "attribute" => node
            .child_by_field_name("object")
            .and_then(|n| root_identifier(n, text)),
        "subscript" => node
            .child_by_field_name("value")
            .and_then(|n| root_identifier(n, text)),
        _ => None,
    }
}
fn mutation_targets(node: Node, text: &str, out: &mut Vec<String>) {
    match node.kind() {
        "attribute" | "subscript" => {
            if let Some(name) = root_identifier(node, text) {
                out.push(name);
            }
        }
        "expression_list" | "pattern_list" | "tuple_pattern" | "list_pattern" | "tuple"
        | "list" => {
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                mutation_targets(child, text, out);
            }
        }
        _ => (),
    }
}
struct Collector<'a> {
    text: &'a str,
    definitions: &'a [Definition],
    indexes: BTreeMap<(String, usize), usize>,
    table: Table,
    visited: usize,
    events: usize,
}
impl Collector<'_> {
    fn add(
        &mut self,
        scope: Option<usize>,
        name: Option<String>,
        kind: Kind,
        conditional: bool,
        node: Node,
    ) -> Result<(), &'static str> {
        self.events += 1;
        if self.events > 8192 {
            return Err("binding_structure_limit");
        }
        if name.as_ref().map(|n| n.len() > 512).unwrap_or(false) {
            return Err("binding_name_limit");
        }
        self.table.scopes.entry(scope).or_default().push(Binding {
            name,
            kind,
            conditional,
            start_line: node.start_position().row,
            end_line: node.end_position().row + usize::from(node.end_position().column > 0),
        });
        Ok(())
    }
    fn walk(
        &mut self,
        node: Node,
        scope: Option<usize>,
        qualifier: &str,
        conditional: bool,
        depth: usize,
    ) -> Result<(), &'static str> {
        self.visited += 1;
        if self.visited > 100_000 || depth > 128 {
            return Err("binding_structure_limit");
        }
        if node.kind() == "decorated_definition" {
            let inner = node
                .child_by_field_name("definition")
                .ok_or("unresolved_decorator")?;
            return self.definition(inner, node, scope, qualifier, conditional, depth);
        }
        if matches!(node.kind(), "function_definition" | "class_definition") {
            return self.definition(node, node, scope, qualifier, conditional, depth);
        }
        if node.kind() == "import_from_statement" {
            let module = node
                .child_by_field_name("module_name")
                .ok_or("unresolved_import")?;
            let module_text = spelling(module, self.text);
            let mut cursor = node.walk();
            if node
                .named_children(&mut cursor)
                .any(|n| n.kind() == "wildcard_import")
            {
                return self.add(
                    scope,
                    None,
                    Kind::Unsupported("wildcard_import"),
                    conditional,
                    node,
                );
            }
            let mut cursor = node.walk();
            for name in node.children_by_field_name("name", &mut cursor) {
                let (imported, alias) = if name.kind() == "aliased_import" {
                    (
                        spelling(
                            name.child_by_field_name("name")
                                .ok_or("unresolved_import")?,
                            self.text,
                        ),
                        spelling(
                            name.child_by_field_name("alias")
                                .ok_or("unresolved_import")?,
                            self.text,
                        ),
                    )
                } else {
                    let n = spelling(name, self.text);
                    (n.clone(), n)
                };
                self.add(
                    scope,
                    Some(alias),
                    Kind::From {
                        module: module_text.clone(),
                        name: imported,
                    },
                    conditional,
                    node,
                )?;
            }
            return Ok(());
        }
        if node.kind() == "import_statement" {
            let mut cursor = node.walk();
            for item in node.children_by_field_name("name", &mut cursor) {
                let (module, alias) = if item.kind() == "aliased_import" {
                    (
                        spelling(
                            item.child_by_field_name("name")
                                .ok_or("unresolved_import")?,
                            self.text,
                        ),
                        spelling(
                            item.child_by_field_name("alias")
                                .ok_or("unresolved_import")?,
                            self.text,
                        ),
                    )
                } else {
                    let full = spelling(item, self.text);
                    let top = full.split('.').next().unwrap().to_owned();
                    (top.clone(), top)
                };
                self.add(scope, Some(alias), Kind::Module(module), conditional, node)?;
            }
            return Ok(());
        }
        if matches!(
            node.kind(),
            "assignment" | "augmented_assignment" | "named_expression"
        ) {
            if let Some(left) = node
                .child_by_field_name("left")
                .or_else(|| node.child_by_field_name("name"))
                .filter(|_| {
                    node.kind() != "assignment" || node.child_by_field_name("right").is_some()
                })
            {
                let mut names = Vec::new();
                named_targets(left, self.text, &mut names);
                for name in names {
                    self.add(
                        scope,
                        Some(name),
                        Kind::Unsupported("assignment_binding"),
                        conditional,
                        node,
                    )?;
                }
                if matches!(left.kind(), "attribute" | "subscript") {
                    if let Some(name) = root_identifier(left, self.text) {
                        self.add(
                            scope,
                            Some(name),
                            Kind::Unsupported("object_attribute_mutation"),
                            conditional,
                            node,
                        )?;
                    }
                }
                let left_text = spelling(left, self.text);
                if left_text.starts_with("globals()[")
                    || left_text.starts_with("locals()[")
                    || (left_text.contains("sys.modules") && left_text.contains("__name__"))
                {
                    self.add(
                        scope,
                        None,
                        Kind::Unsupported("dynamic_namespace_write"),
                        conditional,
                        node,
                    )?;
                }
            }
            // Chained assignments and explicit dynamic namespace writes matter too.
        }
        if node.kind() == "delete_statement" {
            let mut names = Vec::new();
            let mut cursor = node.walk();
            for child in node.named_children(&mut cursor) {
                named_targets(child, self.text, &mut names);
                mutation_targets(child, self.text, &mut names);
                let deleted = spelling(child, self.text);
                if deleted.contains("globals()[")
                    || deleted.contains("locals()[")
                    || (deleted.contains("sys.modules") && deleted.contains("__name__"))
                {
                    self.add(
                        scope,
                        None,
                        Kind::Unsupported("dynamic_namespace_write"),
                        conditional,
                        node,
                    )?;
                }
            }
            for name in names {
                self.add(
                    scope,
                    Some(name),
                    Kind::Unsupported("deleted_binding"),
                    conditional,
                    node,
                )?;
            }
            return Ok(());
        }
        if node.kind() == "call" {
            if let Some(function) = node.child_by_field_name("function") {
                let name = spelling(function, self.text);
                if matches!(name.as_str(), "setattr" | "delattr") {
                    let target = node
                        .child_by_field_name("arguments")
                        .and_then(|args| args.named_child(0));
                    if let Some(target) = target {
                        if let Some(name) = root_identifier(target, self.text) {
                            self.add(
                                scope,
                                Some(name),
                                Kind::Unsupported("object_attribute_mutation"),
                                conditional,
                                node,
                            )?;
                        } else {
                            self.add(
                                scope,
                                None,
                                Kind::Unsupported("dynamic_namespace_write"),
                                conditional,
                                node,
                            )?;
                        }
                    }
                }
                if matches!(name.as_str(), "exec" | "eval")
                    || [
                        "globals().update",
                        "globals().clear",
                        "globals().pop",
                        "globals().__setitem__",
                        "locals().update",
                        "locals().clear",
                    ]
                    .contains(&name.as_str())
                {
                    self.add(
                        scope,
                        None,
                        Kind::Unsupported("dynamic_namespace_write"),
                        conditional,
                        node,
                    )?;
                }
            }
        }
        if node.kind() == "for_statement" {
            if let Some(left) = node.child_by_field_name("left") {
                let mut names = Vec::new();
                named_targets(left, self.text, &mut names);
                for name in names {
                    self.add(
                        scope,
                        Some(name),
                        Kind::Unsupported("loop_binding"),
                        true,
                        node,
                    )?;
                }
            }
        }
        if node.kind() == "lambda" {
            return Ok(());
        }
        if node.kind() == "as_pattern" {
            if let Some(alias) = node.child_by_field_name("alias") {
                let mut names = Vec::new();
                named_targets(alias, self.text, &mut names);
                for name in names {
                    self.add(
                        scope,
                        Some(name),
                        Kind::Unsupported("guarded_alias_binding"),
                        true,
                        node,
                    )?;
                }
            }
        }
        if node.kind() == "match_statement" {
            self.add(
                scope,
                None,
                Kind::Unsupported("unsupported_match_bindings"),
                true,
                node,
            )?;
        }
        let guarded = conditional
            || matches!(
                node.kind(),
                "list_comprehension"
                    | "set_comprehension"
                    | "dictionary_comprehension"
                    | "generator_expression"
                    | "if_statement"
                    | "for_statement"
                    | "while_statement"
                    | "try_statement"
                    | "with_statement"
                    | "match_statement"
            );
        let mut cursor = node.walk();
        for child in node.named_children(&mut cursor) {
            self.walk(child, scope, qualifier, guarded, depth + 1)?;
        }
        Ok(())
    }
    fn definition(
        &mut self,
        node: Node,
        full: Node,
        scope: Option<usize>,
        qualifier: &str,
        conditional: bool,
        depth: usize,
    ) -> Result<(), &'static str> {
        let name = spelling(
            node.child_by_field_name("name").ok_or("unresolved_name")?,
            self.text,
        );
        let qualified = join(qualifier, &name);
        let index = *self
            .indexes
            .get(&(qualified.clone(), full.start_position().row))
            .ok_or("unresolved_definition")?;
        // Linking a class namespace needs its header, not its potentially enormous body.
        self.events += 1;
        if self.events > 8192 {
            return Err("binding_structure_limit");
        }
        self.table.scopes.entry(scope).or_default().push(Binding {
            name: Some(name),
            kind: Kind::Definition(index),
            conditional,
            start_line: self.definitions[index].start_line,
            end_line: self.definitions[index].header_end,
        });
        if node.kind() == "class_definition" {
            if node.child_by_field_name("superclasses").is_some() {
                self.table.inherited.insert(index);
            }
            self.walk(
                node.child_by_field_name("body").ok_or("unresolved_body")?,
                Some(index),
                &qualified,
                false,
                depth + 1,
            )?;
        }
        // Function locals are not class/module attributes. Never descend into them.
        Ok(())
    }
}
pub fn analyze(root: Node, text: &str, definitions: &[Definition]) -> Result<Table, &'static str> {
    let indexes = definitions
        .iter()
        .enumerate()
        .map(|(i, d)| ((d.qualname.clone(), d.start_line), i))
        .collect();
    let mut collector = Collector {
        text,
        definitions,
        indexes,
        table: Table::default(),
        visited: 0,
        events: 0,
    };
    collector.walk(root, None, "", false, 0)?;
    Ok(collector.table)
}
