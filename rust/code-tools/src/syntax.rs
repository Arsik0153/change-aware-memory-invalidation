//! On-demand syntax only. No imports, execution, or whole-repository AST state.
use tree_sitter::{Node, Parser, Tree};

pub struct Analysis {
    pub definitions: Vec<Definition>,
    pub bindings: crate::bindings::Table,
    pub references: crate::relations::Facts,
}

pub const RULE: &str = "python-ts0.20.4/1";
const MAX_PARSE_BYTES: usize = 1024 * 1024;
const MAX_VISITED_NODES: usize = 100_000;
const MAX_DEFINITIONS: usize = 4096;

#[derive(Clone, Debug)]
pub struct Definition {
    pub qualname: String,
    pub name: String,
    pub kind: &'static str,
    pub start_line: usize,
    pub end_line: usize,
    pub header_end: usize,
    /// End of the declaration line, excluding comments before the first statement.
    /// Keep the broader header range for existing context and binding selectors.
    pub signature_end: usize,
    pub start_byte: usize,
    pub end_byte: usize,
}
impl Definition {
    pub fn contains(&self, line: usize) -> bool {
        self.start_line <= line && line < self.end_line
    }
    pub fn header_contains(&self, line: usize) -> bool {
        self.start_line <= line && line < self.header_end
    }
    pub fn metadata(&self, complete: bool, reason: Option<&str>) -> String {
        format!("definition={} kind={} language=python span_bytes={}..{} span_lines={}..{} definition_complete={}{}\n",
            self.qualname,self.kind,self.start_byte,self.end_byte,self.start_line+1,self.end_line,complete,
            reason.map(|r|format!(" reason={r}")).unwrap_or_default())
    }
}
pub enum Resolution {
    Parsed(Vec<Definition>),
    Fallback(&'static str),
}
#[derive(Default)]
pub struct Resolver {
    parser: Option<Parser>,
}
impl Resolver {
    #[cfg(test)]
    pub(crate) fn with_test_timeout(micros: u64) -> Self {
        let mut parser = Parser::new();
        parser.set_language(tree_sitter_python::language()).unwrap();
        parser.set_timeout_micros(micros);
        Self {
            parser: Some(parser),
        }
    }
    fn tree(&mut self, path: &str, text: &str) -> Result<Tree, &'static str> {
        if !path.ends_with(".py") {
            return Err("unsupported_language");
        }
        if text.len() > MAX_PARSE_BYTES {
            return Err("parser_size_limit");
        }
        if self.parser.is_none() {
            let mut parser = Parser::new();
            parser
                .set_language(tree_sitter_python::language())
                .map_err(|_| "parser_unavailable")?;
            parser.set_timeout_micros(250_000);
            self.parser = Some(parser);
        }
        let parser = self.parser.as_mut().unwrap();
        parser.reset();
        let tree = parser.parse(text, None).ok_or("parser_time_limit")?;
        if tree.root_node().has_error() {
            return Err("parse_error");
        }
        Ok(tree)
    }
    fn definitions(tree: &Tree, text: &str) -> Result<Vec<Definition>, &'static str> {
        let mut lines = vec![0];
        for (i, b) in text.bytes().enumerate() {
            if b == b'\n' {
                lines.push(i + 1);
            }
        }
        let mut result = Vec::new();
        let mut visited = 0;
        collect(
            tree.root_node(),
            None,
            text,
            &lines,
            &[],
            0,
            &mut visited,
            &mut result,
        )?;
        Ok(result)
    }
    pub fn resolve(&mut self, path: &str, text: &str) -> Resolution {
        match self
            .tree(path, text)
            .and_then(|tree| Self::definitions(&tree, text))
        {
            Ok(definitions) => Resolution::Parsed(definitions),
            Err(reason) => Resolution::Fallback(reason),
        }
    }
    pub fn analyze(&mut self, path: &str, text: &str) -> Result<Analysis, &'static str> {
        let tree = self.tree(path, text)?;
        let definitions = Self::definitions(&tree, text)?;
        let bindings = crate::bindings::analyze(tree.root_node(), text, &definitions)?;
        let references = crate::relations::analyze(tree.root_node(), text, &definitions)
            .unwrap_or_else(|reason| {
                let mut facts = crate::relations::Facts::default();
                facts.omitted.insert(reason, 1);
                facts
            });
        Ok(Analysis {
            definitions,
            bindings,
            references,
        })
    }
}
fn collect(
    node: Node,
    decorated: Option<Node>,
    text: &str,
    lines: &[usize],
    scope: &[(String, bool)],
    depth: usize,
    visited: &mut usize,
    out: &mut Vec<Definition>,
) -> Result<(), &'static str> {
    *visited += 1;
    if *visited > MAX_VISITED_NODES || out.len() > MAX_DEFINITIONS || depth > 128 {
        return Err("parser_structure_limit");
    }
    if node.kind() == "decorated_definition" {
        if let Some(definition) = node.child_by_field_name("definition") {
            return collect(
                definition,
                Some(node),
                text,
                lines,
                scope,
                depth + 1,
                visited,
                out,
            );
        }
        return Err("unresolved_decorator");
    }
    if matches!(node.kind(), "function_definition" | "class_definition") {
        let name_node = node.child_by_field_name("name").ok_or("unresolved_name")?;
        let name = name_node
            .utf8_text(text.as_bytes())
            .map_err(|_| "unresolved_name")?
            .to_owned();
        let mut names: Vec<_> = scope.iter().map(|(name, _)| name.as_str()).collect();
        names.push(&name);
        let qualname = names.join(".");
        if qualname.len() > 512 {
            return Err("definition_name_limit");
        }
        let full = decorated.unwrap_or(node);
        let start_line = full.start_position().row;
        let mut end_line = full.end_position().row + usize::from(full.end_position().column > 0);
        let physical_lines = lines.len() - usize::from(text.ends_with('\n'));
        if out.len() >= MAX_DEFINITIONS {
            return Err("parser_structure_limit");
        }
        end_line = end_line.max(start_line + 1).min(physical_lines);
        let body = node.child_by_field_name("body").ok_or("unresolved_body")?;
        // The pinned grammar can accept an empty/comment-only suite without has_error.
        let mut body_cursor = body.walk();
        if !body
            .named_children(&mut body_cursor)
            .any(|n| n.kind() != "comment")
        {
            return Err("unresolved_body");
        }
        let header_end = body.start_position().row.max(node.start_position().row + 1);
        let mut cursor = node.walk();
        let signature_end = node
            .children(&mut cursor)
            .find(|child| child.kind() == ":")
            .map(|colon| colon.end_position().row + 1)
            .unwrap_or(header_end);
        let is_class = node.kind() == "class_definition";
        let asynchronous = node
            .child(0)
            .map(|child| child.kind() == "async")
            .unwrap_or(false);
        let method = scope.last().map(|(_, class)| *class).unwrap_or(false);
        let kind = if is_class {
            "class"
        } else if asynchronous && method {
            "async_method"
        } else if asynchronous {
            "async_function"
        } else if method {
            "method"
        } else {
            "function"
        };
        out.push(Definition {
            qualname,
            name: name.clone(),
            kind,
            start_line,
            end_line,
            header_end,
            signature_end,
            start_byte: lines[start_line],
            end_byte: lines.get(end_line).copied().unwrap_or(text.len()),
        });
        let mut scope = scope.to_owned();
        scope.push((name, is_class));
        let mut cursor = body.walk();
        for child in body.named_children(&mut cursor) {
            collect(child, None, text, lines, &scope, depth + 1, visited, out)?;
        }
        return Ok(());
    }
    let mut cursor = node.walk();
    for child in node.named_children(&mut cursor) {
        collect(child, None, text, lines, scope, depth + 1, visited, out)?;
    }
    Ok(())
}
