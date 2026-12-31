// Replace only producer-validated whole exchanges. Unchanged JS values keep identity.
import { isDeepStrictEqual, types } from 'node:util';
const failure = code => Object.assign(new Error(code), { code });
// Only pinned OpenCode Effect Schema LLM.Message wrappers are recognized.
// Inspect the inherited brand descriptor without invoking its getter.
function schemaMessage(prototype, rejectProxies = false) {
  let producer = false;
  for (let parent = prototype; parent && parent !== Object.prototype; parent = Object.getPrototypeOf(parent)) {
    if (rejectProxies && types.isProxy(parent)) return false;
    const descriptors = Object.getOwnPropertyDescriptors(parent);
    if (Object.hasOwn(descriptors, 'toJSON')) return false;
    if (Object.hasOwn(descriptors, '~effect/Schema/Class/LLM.Message')) producer = true;
  }
  return producer;
}
function jsonSafe(value, seen = new Set(), location = 'opaque') {
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return true;
  if (typeof value === 'number') return Number.isFinite(value);
  if (typeof value !== 'object' || seen.has(value)) return false;
  const prototype = Object.getPrototypeOf(value);
  if (!Array.isArray(value) && prototype !== Object.prototype && prototype !== null
      && (location !== 'envelope' || !schemaMessage(prototype))) return false;
  if (Reflect.ownKeys(value).some(key => typeof key !== 'string')) return false;
  seen.add(value);
  const descriptors = Object.getOwnPropertyDescriptors(value);
  const safe = Object.entries(descriptors).every(([key, item]) => {
    if (item.get || item.set || !('value' in item)) return false;
    if (!item.enumerable && !(Array.isArray(value) && key === 'length')) return false;
    // Only direct producer envelope/part optionals have no serialized value.
    const optional = item.value === undefined && (
      location === 'envelope' && ['assistant', 'tool'].includes(value.role) && ['metadata', 'options'].includes(key)
      || location === 'part' && ['tool-call', 'tool-result'].includes(value.type) && ['namespace', 'cache', 'metadata'].includes(key));
    const child = location === 'exchange' && Array.isArray(value) ? 'envelope'
      : location === 'envelope' && key === 'content' && Array.isArray(item.value) ? 'content'
      : location === 'content' && Array.isArray(value) ? 'part' : 'opaque';
    return optional || jsonSafe(item.value, seen, child);
  });
  seen.delete(value); return safe;
}
export function project(original, result) {
  if (result.audit?.status !== 'projected') return original;
  if (!Array.isArray(result.replacements) || !result.replacements.length) throw failure('cami_projection_missing');
  const output = []; let offset = 0;
  for (const replacement of result.replacements) {
    const { start, end, receipt } = replacement;
    if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < offset || start >= end
        || end > original.length || !jsonSafe(original.slice(start, end), new Set(), 'exchange') || !jsonSafe(receipt)) throw failure('cami_projection_unsafe');
    output.push(...original.slice(offset, start), receipt); offset = end;
  }
  output.push(...original.slice(offset));
  // Compare serialized values, independent of Rust's object-key ordering.
  // The parsed copy is used only for validation; original JS values stay in output.
  if (!isDeepStrictEqual(JSON.parse(JSON.stringify(output)), result.messages)) throw failure('cami_projection_mismatch');
  return output;
}

// A short request must not mask a frame limit, a serde_json parse failure or
// a custom conversion. Count both copies of each tool output, measuring equal
// long strings once per request. Near the limit, use the original transport.
function fitsFrame(request, limit) {
  const sizes = new Map();
  let remaining = limit - 256; // room for the numeric ID, LF and reply audit
  let nodes = 0;
  function fits(value, depth, location = 'opaque') {
    // Bound preflight work, including cycles, well below serde_json's depth limit.
    if (++nodes > 32768 || depth > 32 || remaining < 0) return false;
    if (typeof value === 'string') {
      if (value.length > remaining) return false;
      if (value.length < 128) {
        if (!value.isWellFormed()) return false;
        remaining -= 2 + 6 * value.length; // at most one \uXXXX per code unit
      } else {
        if (!sizes.has(value)) {
          if (!value.isWellFormed()) return false;
          sizes.set(value, Buffer.byteLength(JSON.stringify(value)));
        }
        remaining -= sizes.get(value);
      }
      return remaining >= 0;
    }
    if (value === null || typeof value === 'boolean' || Number.isSafeInteger(value)) {
      remaining -= 20;
      return remaining >= 0;
    }
    // Both boxed primitives and raw JSON fragments serialize via internal
    // slots even with a plain or null prototype and no own serializer.
    if (typeof value !== 'object' || types.isProxy(value) || types.isBoxedPrimitive(value)
        || JSON.isRawJSON?.(value)) return false;
    const array = Array.isArray(value);
    const prototype = Object.getPrototypeOf(value);
    if (array && prototype !== Array.prototype) return false;
    if (!array && prototype !== Object.prototype && prototype !== null
        && (location !== 'envelope' || !schemaMessage(prototype, true))) return false;
    if ('toJSON' in value) return false;
    // No inherited field reads on producer wrappers during the shape checks.
    if (location === 'envelope' && (!Object.hasOwn(value, 'role') || !Object.hasOwn(value, 'content')
        || (!Object.hasOwn(value, 'id') && 'id' in value))) return false;
    const keys = Reflect.ownKeys(value);
    const length = array ? value.length : keys.length;
    if (array && keys.length !== length + 1) return false;
    remaining -= 2 + 2 * length; // brackets, commas and colons
    for (let i = 0; i < length; i++) {
      const key = keys[i];
      if (array ? key !== String(i) : typeof key !== 'string' || !fits(key, depth + 1)) return false;
      const item = Object.getOwnPropertyDescriptor(value, key);
      if (!item.enumerable || !('value' in item)) return false;
      // Undefined producer optionals are absent on the wire.
      if (item.value === undefined && (location === 'envelope' && ['metadata', 'options'].includes(key)
          || location === 'part' && ['namespace', 'cache', 'metadata'].includes(key))) continue;
      const child = value === request.messages ? 'envelope'
        : location === 'envelope' && key === 'content' ? 'content'
        : location === 'content' && array ? 'part' : 'opaque';
      if (!fits(item.value, depth + 1, child)) return false;
    }
    return remaining >= 0;
  }
  return fits(request, 0);
}

// retention::boundary cannot find an idle before the only user at index zero.
// Restrict the shortcut to ordinary tool steps with no observed session events.
// Rust remains the sole authority on eligibility, budgets and the no-op audit.
export function activeFirstTurn(request, limit) {
  const { session_id, raw, messages, events } = request;
  // At most 256 raw and 511 outgoing messages, below both Rust count limits.
  if (events.length || typeof session_id !== 'string' || !session_id.startsWith('ses_')
      || types.isProxy(raw) || types.isProxy(messages) || !Array.isArray(raw) || !Array.isArray(messages)
      || raw.length < 2 || raw.length > 256 || messages.length !== 2 * raw.length - 1
      || !String.prototype.isWellFormed || !fitsFrame(request, limit)) return false;
  const user = raw[0], outgoing = messages[0];
  if (user?.type !== 'user' || user.metadata?.background || typeof user.text !== 'string'
      || typeof user.id !== 'string' || outgoing?.role !== 'user' || outgoing.id !== user.id
      || !Array.isArray(outgoing.content) || outgoing.content.length !== 1
      || outgoing.content[0]?.type !== 'text' || outgoing.content[0].text !== user.text) return false;
  const ids = new Set([user.id]);
  for (let i = 1; i < raw.length; i++) {
    const m = raw[i], call = messages[2 * i - 1], result = messages[2 * i];
    if (m?.type !== 'assistant' || m.metadata?.background || m.finish !== 'tool-calls'
        || typeof m.id !== 'string' || ids.has(m.id) || !Array.isArray(m.content)
        || call?.role !== 'assistant' || call.id !== m.id || !Array.isArray(call.content)
        || result?.role !== 'tool' || !Array.isArray(result.content)
        || m.content.length !== 1 || call.content.length !== 1 || result.content.length !== 1) return false;
    ids.add(m.id);
    const tool = m.content[0], input = call.content[0], output = result.content[0];
    if (tool?.type !== 'tool' || tool.state?.status !== 'completed' || tool.state.metadata?.background
        || input?.type !== 'tool-call' || output?.type !== 'tool-result'
        || typeof tool.id !== 'string' || tool.id !== input.id || tool.id !== output.id
        || typeof tool.name !== 'string' || tool.name !== input.name || tool.name !== output.name
        || output.result?.type !== 'text' || typeof output.result.value !== 'string'
        || !Array.isArray(tool.state.content) || tool.state.content.length !== 1
        || tool.state.content[0]?.type !== 'text' || tool.state.content[0].text !== output.result.value) return false;
  }
  return true;
}

export async function prepareProjection(client, request, limit) {
  if (activeFirstTurn(request, limit)) {
    // Send the real first user pair. Keep archive startup, root checks and
    // audit policy in Rust. Never publish a projection from this prefix.
    const prefix = { ...request, raw: [request.raw[0]], messages: [request.messages[0]] };
    const { audit } = await client.prepare(prefix);
    if (audit?.status === 'no-op' && audit.reason === 'no closed previous user turn'
        && audit.raw_history_modified === false && Number.isSafeInteger(audit.budget_bytes)) return { audit };
  }
  return client.prepare(request);
}
