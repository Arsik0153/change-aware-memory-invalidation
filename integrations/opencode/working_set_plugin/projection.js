// Replace only producer-validated whole exchanges. Unchanged JS values keep identity.
import { isDeepStrictEqual } from 'node:util';
const failure = code => Object.assign(new Error(code), { code });
function jsonSafe(value, seen = new Set(), location = 'opaque') {
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return true;
  if (typeof value === 'number') return Number.isFinite(value);
  if (typeof value !== 'object' || seen.has(value)) return false;
  const prototype = Object.getPrototypeOf(value);
  if (!Array.isArray(value) && prototype !== Object.prototype && prototype !== null) {
    // Pinned OpenCode exposes Effect Schema LLM.Message wrappers. Only their
    // own protocol fields enter the archive. No nested classes or serializers.
    if (location !== 'envelope') return false;
    let producer = false;
    for (let parent = prototype; parent && parent !== Object.prototype; parent = Object.getPrototypeOf(parent)) {
      const descriptors = Object.getOwnPropertyDescriptors(parent);
      if (Object.hasOwn(descriptors, 'toJSON')) return false;
      // The schema brand is an inherited getter. Recognize its descriptor only.
      if (Object.hasOwn(descriptors, '~effect/Schema/Class/LLM.Message')) producer = true;
    }
    if (!producer) return false;
  }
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
