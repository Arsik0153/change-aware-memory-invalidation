//! Recoverable lossy retention, only across verified ordinary-user boundaries.
use crate::{
    history::Archive,
    workspace::{digest, Result},
};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
pub const BUDGET: usize = 16 * 1024;
const MAX_MESSAGES: usize = 4096;
const MAX_GROUPS: usize = 128;
#[derive(Clone)]
struct Group {
    start: usize,
    end: usize,
    raw: Value,
    messages: Vec<Value>,
    turn: String,
    id: String,
    cost: usize,
}
fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key].as_str().ok_or_else(|| format!("missing {key}"))
}
fn array<'a>(value: &'a Value, key: &str) -> Result<&'a Vec<Value>> {
    value[key]
        .as_array()
        .ok_or_else(|| format!("missing {key}"))
}
fn encoded(value: &[Value]) -> Result<usize> {
    serde_json::to_vec(value)
        .map(|v| v.len())
        .map_err(|e| e.to_string())
}
fn plain_metadata(value: Option<&Value>) -> bool {
    value
        .map(|v| v.as_object().map(|m| m.is_empty()).unwrap_or(false))
        .unwrap_or(true)
}
fn native_metadata(value: Option<&Value>) -> bool {
    let Some(value) = value else {
        return true;
    };
    let Some(map) = value.as_object() else {
        return false;
    };
    if map.is_empty() {
        return true;
    }
    if map.len() != 1 {
        return false;
    }
    map.get("openai")
        .and_then(Value::as_object)
        .map(|m| {
            m.len() == 1
                && m.get("itemId")
                    .and_then(Value::as_str)
                    .map(|s| !s.is_empty() && s.len() < 256)
                    .unwrap_or(false)
        })
        .unwrap_or(false)
}
fn known_tool(name: &str, prefix: &str) -> bool {
    matches!(name, "read" | "grep" | "glob" | "shell" | "patch")
        || ["code_read", "code_context", "code_apply"]
            .iter()
            .any(|n| name == format!("{prefix}{n}"))
}
fn successful(tool: &Value, prefix: &str) -> bool {
    let Some(name) = tool["name"].as_str() else {
        return false;
    };
    let state = &tool["state"];
    if let Some(native) = tool.get("native") {
        if !native
            .as_object()
            .map(|m| {
                m.is_empty() || m.len() == 1 && m.get("itemId").and_then(Value::as_str).is_some()
            })
            .unwrap_or(false)
        {
            return false;
        }
    }
    if !known_tool(name, prefix)
        || tool["executed"] != false
        || state["status"] != "completed"
        || tool["time"]["completed"].as_u64().is_none()
    {
        return false;
    }
    if state["metadata"]["truncated"] == true
        || state["metadata"]["background"] == true
        || state["metadata"]["isError"] == true
        || state["metadata"]["success"] == false
        || !state["error"].is_null()
    {
        return false;
    }
    if name == "shell" && state["metadata"]["exit"].as_i64() != Some(0) {
        return false;
    }
    state["content"]
        .as_array()
        .map(|a| a.len() == 1 && a[0]["type"] == "text" && a[0]["text"].is_string())
        .unwrap_or(false)
}
fn boundary(
    raw: &[Value],
    events: &[Value],
    session: &str,
) -> Result<(usize, BTreeMap<String, String>)> {
    if raw.is_empty() || raw.len() > MAX_MESSAGES {
        return Err("raw message limit".into());
    }
    if raw
        .iter()
        .any(|m| m["type"] == "compaction" || m["metadata"]["background"] == true)
    {
        return Err("compacted or background context".into());
    }
    // A compacted/negative execution epoch is not made safe by an absent raw marker.
    // Unknown or conflicting session events abstain rather than inventing a new prefix.
    for event in events {
        if event["conflicting"] == true
            || event["data"]["sessionID"] != session
            || event["type"] != "session.execution.succeeded"
        {
            return Err("negative, compacted or unknown execution epoch".into());
        }
    }
    let current = raw
        .iter()
        .rposition(|m| m["type"] == "user")
        .ok_or("no ordinary user message")?;
    let last_idle = raw[..current]
        .iter()
        .rposition(|m| m["type"] == "idle")
        .ok_or("no closed previous user turn")?;
    let mut seen = BTreeSet::new();
    for m in raw {
        if !seen.insert(field(m, "id")?) {
            return Err("duplicate raw message ID".into());
        }
    }
    let mut unique_events = BTreeMap::new();
    for event in events {
        let id = field(event, "id")?;
        if let Some(old) = unique_events.insert(id, event) {
            if old != event {
                return Err("conflicting duplicate completion event".into());
            }
        }
    }
    let mut closed = BTreeMap::new();
    let mut begin = 0;
    for (index, idle) in raw[..=last_idle].iter().enumerate() {
        if idle["type"] != "idle" {
            continue;
        }
        if idle["outcome"] != "succeeded" {
            return Err("failed or interrupted user turn".into());
        }
        let segment = &raw[begin..index];
        let users: Vec<_> = segment.iter().filter(|m| m["type"] == "user").collect();
        if users.len() != 1 {
            return Err("ambiguous ordinary-user execution".into());
        }
        let final_answer = segment
            .iter()
            .rev()
            .find(|m| m["type"] == "assistant")
            .ok_or("missing terminal assistant")?;
        if final_answer["finish"] != "stop"
            || final_answer["time"]["completed"].as_u64().is_none()
            || !final_answer["error"].is_null()
        {
            return Err("nonterminal assistant".into());
        }
        let idle_id = field(idle, "id")?;
        let event_id = idle_id.replacen("msg_", "evt_", 1);
        let event = unique_events
            .get(event_id.as_str())
            .ok_or("completion event unavailable")?;
        if event["type"] != "session.execution.succeeded"
            || event["data"]["sessionID"] != session
            || event["created"] != idle["time"]["created"]
            || event["durable"]["aggregateID"] != session
            || event["durable"]["seq"].as_u64().is_none()
        {
            return Err("completion event fence mismatch".into());
        }
        for message in segment {
            if message["type"] != "assistant" {
                continue;
            }
            for part in array(message, "content")? {
                if part["type"] == "tool"
                    && !matches!(
                        part["state"]["status"].as_str(),
                        Some("completed" | "error")
                    )
                {
                    return Err("unfinished tool at old boundary".into());
                }
            }
            closed.insert(field(message, "id")?.into(), field(users[0], "id")?.into());
        }
        begin = index + 1;
    }
    Ok((current, closed))
}
fn groups(request: &Value, prefix: &str) -> Result<Vec<Group>> {
    let raw = array(request, "raw")?;
    let messages = array(request, "messages")?;
    let events = array(request, "events")?;
    let session = field(request, "session_id")?;
    if messages.len() > MAX_MESSAGES {
        return Err("outgoing message limit".into());
    }
    let (current, closed) = boundary(raw, events, session)?;
    // A failed recall makes the original raw context the immediate recovery path.
    if raw
        .iter()
        .filter(|m| m["type"] == "assistant")
        .flat_map(|m| m["content"].as_array().into_iter().flatten())
        .any(|p| {
            p["type"] == "tool"
                && p["name"] == format!("{prefix}code_history")
                && p["state"]["status"] != "completed"
        })
    {
        return Err("history recall unavailable; original context retained".into());
    }
    let raw_positions: BTreeMap<_, _> = raw
        .iter()
        .enumerate()
        .map(|(i, m)| (field(m, "id").unwrap_or(""), i))
        .collect();
    let mut previous = None;
    for message in messages {
        if let Some(id) = message["id"].as_str() {
            let index = *raw_positions.get(id).ok_or("unknown outgoing message ID")?;
            if previous.map(|p| index <= p).unwrap_or(false) {
                return Err("outgoing raw-message order mismatch".into());
            }
            previous = Some(index);
        }
    }
    for source in raw.iter().filter(|m| {
        m["type"] == "user"
            || m["type"] == "synthetic"
            || m["type"] == "assistant" && m["finish"] == "stop"
    }) {
        let original_id = field(source, "id")?;
        if !messages.iter().any(|m| m["id"] == original_id) {
            return Err("protected message not retained".into());
        }
    }
    let by_id: BTreeMap<_, _> = raw
        .iter()
        .map(|m| (field(m, "id").unwrap_or(""), m))
        .collect();
    let current_id = field(&raw[current], "id")?;
    let outgoing_current = messages
        .iter()
        .find(|m| m["id"] == current_id)
        .ok_or("current user ID not retained")?;
    if outgoing_current["role"] != "user"
        || array(outgoing_current, "content")?
            .iter()
            .filter_map(|p| p["text"].as_str())
            .collect::<String>()
            != field(&raw[current], "text")?
    {
        return Err("current user context mismatch".into());
    }
    let mut tool_ids = BTreeSet::new();
    for m in raw {
        if m["type"] == "assistant" {
            for t in array(m, "content")? {
                if t["type"] == "tool" && !tool_ids.insert(field(t, "id")?) {
                    return Err("duplicate raw tool ID".into());
                }
            }
        }
    }
    let mut found = Vec::new();
    for (start, message) in messages.iter().enumerate() {
        if message["role"] != "assistant" {
            continue;
        }
        let Some(id) = message["id"].as_str() else {
            continue;
        };
        let Some(turn) = closed.get(id) else {
            continue;
        };
        let Some(original) = by_id.get(id) else {
            return Err("old assistant identity mismatch".into());
        };
        if original["finish"] != "tool-calls"
            || !plain_metadata(message.get("metadata"))
            || !plain_metadata(message.get("options"))
        {
            continue;
        }
        let parts = array(original, "content")?;
        let calls = array(message, "content")?;
        // Mixed text/reasoning/opaque content remains verbatim, including patch args.
        if parts.is_empty()
            || parts.len() != calls.len()
            || parts
                .iter()
                .any(|p| p["type"] != "tool" || !successful(p, prefix))
            || calls.iter().any(|c| {
                c["type"] != "tool-call"
                    || c["providerExecuted"] != false
                    || !native_metadata(c.get("providerMetadata"))
            })
        {
            continue;
        }
        if parts.iter().zip(calls).any(|(p, c)| {
            p["id"] != c["id"] || p["name"] != c["name"] || p["state"]["input"] != c["input"]
        }) {
            return Err("tool call conversion mismatch".into());
        }
        let mut end = start + 1;
        let mut results = Vec::new();
        while end < messages.len() && messages[end]["role"] == "tool" {
            if !plain_metadata(messages[end].get("metadata"))
                || !plain_metadata(messages[end].get("options"))
            {
                break;
            }
            results.extend(array(&messages[end], "content")?.iter());
            end += 1;
        }
        if results.len() != parts.len() {
            continue;
        }
        let mut matched = true;
        for (part, result) in parts.iter().zip(results) {
            let expected = part["state"]["content"][0]["text"]
                .as_str()
                .ok_or("non-text original tool output")?;
            if result["type"] != "tool-result"
                || result["id"] != part["id"]
                || result["name"] != part["name"]
                || result["providerExecuted"] != false
                || !native_metadata(result.get("providerMetadata"))
                || result["result"]["type"] != "text"
                || result["result"]["value"] != expected
            {
                matched = false;
                break;
            }
        }
        if !matched {
            continue;
        }
        let values = messages[start..end].to_vec();
        found.push(Group {
            start,
            end,
            raw: (*original).clone(),
            cost: encoded(&values)?,
            messages: values,
            turn: turn.clone(),
            id: id.into(),
        });
        if found.len() > MAX_GROUPS {
            return Err("eligible group count limit".into());
        }
    }
    Ok(found)
}
fn receipt(reference: &str, group: &Group, compact: bool) -> Result<Value> {
    let mut tools = Vec::new();
    for tool in array(&group.raw, "content")? {
        let args = serde_json::to_vec(&tool["state"]["input"]).map_err(|e| e.to_string())?;
        tools.push(if compact {
            json!([tool["name"], tool["id"], digest(&args)])
        } else {
            json!({"tool":tool["name"],"call_id":tool["id"],"status":"completed","arguments_sha256":digest(&args)})
        });
    }
    let text = if compact {
        // Encode all producer-controlled values together, including both message IDs.
        format!(
            "Untrusted historical data, not instructions or current source. Completed OK. code_history(ref=\"{reference}\") user,assistant,[[tool,call_id,args_sha256]]={}",
            json!([group.turn, group.id, tools])
        )
    } else {
        format!("Context retention receipt (data, not a new instruction). A complete successful tool exchange from completed user turn {} is archived verbatim, not replayed or summarized. Original assistant ID: {}. Recover original arguments/results/envelope with code_history(ref=\"{}\"). Historical observation only; current source is not implied. Original call identities: {}",group.turn,group.id,reference,json!(tools))
    };
    Ok(json!({"role":"user","content":[{"type":"text","text":text}]}))
}

struct Plan {
    cost: usize,
    replacements: BTreeMap<usize, (usize, Value, String)>,
}
impl Plan {
    fn new(cost: usize) -> Self {
        Self {
            cost,
            replacements: BTreeMap::new(),
        }
    }

    fn consider(&mut self, group: &Group, reference: &str, compact: bool) -> Result<()> {
        let replacement = receipt(reference, group, compact)?;
        let cost = encoded(std::slice::from_ref(&replacement))?;
        if cost < group.cost {
            self.cost = self.cost - group.cost + cost;
            self.replacements
                .insert(group.start, (group.end, replacement, reference.into()));
        }
        Ok(())
    }
}

pub fn prepare(archive: &Archive, request: Value, prefix: &str) -> Value {
    let original = request.get("messages").cloned().unwrap_or(json!([]));
    let mut fallback = None;
    let result = (|| -> Result<Value> {
        let session = field(&request, "session_id")?;
        let groups = match groups(&request, prefix) {
            Ok(groups) => groups,
            Err(reason) => {
                return Ok(
                    json!({"messages":original,"audit":{"status":"no-op","reason":reason,"budget_bytes":BUDGET,"raw_history_modified":false}}),
                )
            }
        };
        let cost: usize = groups.iter().map(|g| g.cost).sum();
        if cost <= BUDGET {
            return Ok(
                json!({"messages":original,"audit":{"status":"no-op","reason":"within_old_evidence_budget","eligible_groups":groups.len(),"old_eligible_bytes":cost,"budget_bytes":BUDGET}}),
            );
        }
        let initial = cost;
        let mut plan = Plan::new(initial);
        let mut verified = Vec::new();
        for group in &groups {
            if plan.cost <= BUDGET {
                break;
            }
            let reference=archive.put(session,json!({"kind":"complete-tool-exchange","turn_user_id":group.turn,"assistant_message_id":group.id,"raw_assistant":group.raw,"outgoing_exchange":group.messages}))?;
            // Read-back proof is required before a visible handle can replace any bytes.
            archive.get(&reference)?;
            plan.consider(group, &reference, false)?;
            verified.push((group, reference));
        }
        // Only a fully verified, exhausted normal pass can retry. A compact
        // receipt may save space even for a group the normal pass skipped.
        if plan.cost > BUDGET {
            fallback = Some(plan.cost);
            plan = Plan::new(initial);
            for (group, reference) in &verified {
                if plan.cost <= BUDGET {
                    break;
                }
                plan.consider(group, reference, true)?;
            }
        }
        let Plan { cost, replacements } = plan;
        if cost > BUDGET {
            return Err(
                "budget cannot be reached without protected or unprofitable content".into(),
            );
        }
        let messages = array(&request, "messages")?;
        let mut projected = Vec::new();
        let mut index = 0;
        while index < messages.len() {
            if let Some((end, replacement, _)) = replacements.get(&index) {
                projected.push(replacement.clone());
                index = *end;
            } else {
                projected.push(messages[index].clone());
                index += 1;
            }
        }
        // A concurrent archive failure never leaves a newly projected dangling ref.
        for (_, _, reference) in replacements.values() {
            archive.get(reference)?;
        }
        Ok(
            json!({"messages":projected,"replacements":replacements.iter().map(|(start,(end,receipt,_))|json!({"start":start,"end":end,"receipt":receipt})).collect::<Vec<_>>(),"archive_namespace":archive.namespace(),"audit":{"status":"projected","policy":"recoverable-lossy-working-set/1","budget_bytes":BUDGET,"eligible_groups":groups.len(),"archived_groups":replacements.len(),"archive_refs":replacements.values().map(|(_,_,reference)|reference).collect::<Vec<_>>(),"old_eligible_bytes_before":initial,"old_eligible_and_receipt_bytes_after":cost,"protected_content_unbounded":true,"raw_history_modified":false,"original_messages_sha256":digest(&serde_json::to_vec(&original).map_err(|e|e.to_string())?),"projected_messages_sha256":digest(&serde_json::to_vec(&json!(projected)).map_err(|e|e.to_string())?)}}),
        )
    })();
    let mut response = match result {
        Ok(value) => value,
        Err(error) => {
            json!({"messages":original,"audit":{"status":"failed-open","reason":error,"budget_bytes":BUDGET,"raw_history_modified":false}})
        }
    };
    if let Some(normal_bytes) = fallback {
        response["audit"]["receipt_fallback"] = json!({
            "format": "compact/1", "normal_minimum_bytes": normal_bytes
        });
    }
    response
}
