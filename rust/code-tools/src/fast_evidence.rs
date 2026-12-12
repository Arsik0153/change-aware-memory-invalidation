//! One physical copy per overlapping interval on this page. Unit metadata
//! stays in request order, even when the covering body occurs later.
use super::*;
use std::fmt::Write;

struct Span {
    owner: usize,
    body: Block,
}

fn contains(outer: &Block, inner: &Block) -> bool {
    outer.path == inner.path
        && outer.hash == inner.hash
        && outer.start <= inner.start
        && inner.end <= outer.end
}

fn spans(blocks: &[&Block]) -> Result<Vec<Span>> {
    let mut order: Vec<_> = blocks
        .iter()
        .copied()
        .enumerate()
        .filter(|(_, b)| b.omitted.is_none())
        .collect();
    order.sort_by_key(|(_, b)| (&b.path, &b.hash, b.start, std::cmp::Reverse(b.end)));
    let mut spans: Vec<Span> = Vec::new();
    for (owner, block) in order {
        if block.source.len() != block.end - block.start {
            return Err("invalid source interval".into());
        }
        if let Some(last) = spans.last_mut() {
            let outer = &mut last.body;
            if contains(outer, block) {
                continue;
            }
            if outer.path == block.path && outer.hash == block.hash && block.start < outer.end {
                // Both slices come from a hash-validated UTF-8 snapshot.
                outer
                    .source
                    .push_str(&block.source[outer.end - block.start..]);
                outer.end = block.end;
                outer.last_line = block.last_line;
                if outer.first_line == 0 || outer.last_line == 0 {
                    outer.first_line = 0;
                    outer.last_line = 0;
                }
                outer.eof = block.eof;
                outer.whole_file = outer.start == 0 && outer.eof;
                outer.definition = false;
                outer.label = "union".into();
                continue;
            }
        }
        spans.push(Span {
            owner,
            body: block.clone(),
        });
    }
    Ok(spans)
}

fn kind(block: &Block) -> &'static str {
    if block.whole_file {
        "file"
    } else if block.definition {
        "definition"
    } else {
        "range"
    }
}

fn write_body(output: &mut String, id: usize, file: &str, b: &Block) {
    writeln!(
        output,
        "B{id} {file} {} bytes={}..{} lines={}..{} complete={} eof={} file_lines={} body_bytes={}",
        b.label,
        b.start,
        b.end,
        b.first_line,
        b.last_line,
        kind(b),
        u8::from(b.eof),
        b.file_lines,
        b.source.len()
    )
    .unwrap();
    output.push_str(&b.source);
    if !b.source.ends_with('\n') {
        output.push('\n');
    }
}

pub(super) fn render(units: &[&Unit], ids: &BTreeMap<(String, String), String>) -> Result<String> {
    let blocks: Vec<_> = units.iter().flat_map(|u| &u.blocks).collect();
    let spans = spans(&blocks)?;
    let mut output = String::new();
    let mut id = 0;
    for unit in units {
        output.push_str(&unit.label);
        for b in &unit.blocks {
            let file = &ids[&(b.path.clone(), b.hash.clone())];
            if let Some(span) = spans.iter().find(|s| contains(&s.body, b)) {
                let owner = span.owner;
                let union = span.body.end != blocks[owner].end;
                let body_id = if union { blocks.len() + owner } else { owner };
                if id != body_id {
                    writeln!(output,"{file} {} bytes={}..{} lines={}..{} complete={} eof={} source_in=B{body_id}",
                        b.label,b.start,b.end,b.first_line,b.last_line,kind(b),u8::from(b.eof)).unwrap();
                }
                if id == owner {
                    write_body(&mut output, body_id, file, &span.body);
                }
            } else if let Some(reason) = b.omitted {
                writeln!(output,"B{id} {file} {} bytes={}..{} lines={}..{} complete=false eof=0 file_lines={} body_bytes=0 source_omitted=true reason={reason}",
                    b.label,b.start,b.end,b.first_line,b.last_line,b.file_lines).unwrap();
            } else {
                return Err("uncovered source interval".into());
            }
            id += 1;
        }
    }
    Ok(output)
}
