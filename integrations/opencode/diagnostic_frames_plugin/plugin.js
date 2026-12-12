import { realpath } from 'node:fs/promises';
import { isAbsolute, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isDeepStrictEqual } from 'node:util';
import { compact } from './frames.js';

const id = 'cami.diagnostic_frames';
const entry = fileURLToPath(import.meta.url);
const agent = 'rust_tools';
const pinned = model => model?.providerID === 'openai' && model.id === 'gpt-6.1-sol' && model.variant === 'high';
const validID = value => typeof value === 'string' && /^[\w-]{1,256}$/.test(value);
const only = (obj, keys) => Object.keys(obj).every(key => keys.includes(key));
const field = (obj, key) => obj && Object.getOwnPropertyDescriptor(obj, key)?.value;
const exitText = 'Exited with code 1';

function hasFailure(messages) {
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = field(messages, i);
    if (field(message, 'role') === 'user') break;
    if (field(message, 'role') !== 'tool') continue;
    const part = field(field(message, 'content'), '0');
    const parts = field(field(part, 'result'), 'value');
    if (field(part, 'name') === 'shell' && field(field(parts, '1'), 'text') === exitText) return true;
  }
  return false;
}

async function inventory(api, root) {
  const { location, data } = await api.plugin.list();
  if (api.app?.version !== '2.2.5' || location?.directory !== root
      || !Array.isArray(data) || data.length > 256) return;
  const seen = new Set();
  for (const item of data) {
    if (!item.id || seen.has(item.id) || item.state?.status !== 'active') return;
    seen.add(item.id);
    if (item.id === id) {
      if (item.source.type !== 'local' || ![entry, dirname(entry)].includes(item.source.path)) return;
    } else if (item.source.type !== 'builtin') return;
  }
  if (seen.has(id) && seen.has('opencode.tool.shell')) return JSON.stringify(data);
}

function eligible(event) {
  const tools = event.tools;
  return event.agent === agent && pinned(event.model) && validID(event.sessionID) && event.sessionID.startsWith('ses')
    && [undefined, 'disabled'].includes(event.options?.truncation)
    && tools?.shell?.input && tools.cami_code_code_get?.input
    && !Object.keys(tools).some(key => key.startsWith('cami_code_') && key !== 'cami_code_code_get');
}

// Only inspect bounded data records. Effect's inherited Message brand never
// needs to be evaluated. Capture undefined optionals and object identities too.
function snapshot(messages) {
  const values = [];
  let budget = 2 ** 21;
  function visit(value, depth) {
    if (depth > 14 || values.length > 40000) throw Error('context limit');
    values.push(value);
    if (typeof value === 'string') {
      if ((budget -= value.length) < 0) throw Error('text limit');
      return;
    }
    if (value == null || typeof value === 'boolean' || Number.isFinite(value)) return;
    if (typeof value !== 'object') throw Error('opaque context');
    const proto = Object.getPrototypeOf(value), keys = Reflect.ownKeys(value);
    if (keys.length > 4097) throw Error('key limit');
    if (Array.isArray(value)) {
      if (proto !== Array.prototype || keys.length !== value.length + 1
          || keys.some((key, i) => key !== (i === value.length ? 'length' : String(i))))
        throw Error('array shape');
    } else if (proto !== Object.prototype && proto !== null) {
      let branded = false;
      if (depth !== 1) throw Error('opaque part');
      for (let p = proto; p && p !== Object.prototype; p = Object.getPrototypeOf(p)) {
        if (Object.hasOwn(p, 'toJSON')) throw Error('serializer');
        branded ||= Object.hasOwn(p, '~effect/Schema/Class/LLM.Message');
      }
      if (!branded) throw Error('unknown message');
    }
    values.push(proto, keys.length);
    for (const key of keys) {
      const desc = Object.getOwnPropertyDescriptor(value, key);
      if (typeof key !== 'string' || !('value' in desc) || (!desc.enumerable && !(Array.isArray(value) && key === 'length')))
        throw Error('opaque field');
      values.push(key);
      visit(desc.value, depth + 1);
    }
  }
  visit(messages, 0);
  return values;
}

function uniqueParts(messages, type, partID) {
  let count = 0;
  for (const message of messages) {
    if (message.content === undefined) continue;
    if (!Array.isArray(message.content) || message.content.length > 512) return false;
    for (const part of message.content) if (part.type === type && part.id === partID) count++;
  }
  return count === 1;
}

function sameProvider(part, raw) {
  const payload = part.type === 'tool-call' ? 'input' : 'result';
  return only(part, ['id', 'type', 'name', 'namespace', 'providerExecuted', 'cache', 'metadata', 'providerMetadata', payload])
    && part.name === 'shell' && part.id === raw.id && part.namespace === undefined
    && part.cache === undefined && part.metadata === undefined && part.providerExecuted === raw.executed
    && isDeepStrictEqual(part.providerMetadata, raw.native === undefined ? undefined : { openai: raw.native });
}

function verified(messages, raw, user, index) {
  const assistant = messages[index - 1], result = messages[index].content[0];
  const matches = raw.filter(m => m.id === assistant.id);
  const source = matches[0];
  if (!validID(assistant.id) || matches.length !== 1 || raw.indexOf(source) <= raw.indexOf(user)
      || messages.filter(m => m.id === assistant.id).length !== 1
      || source.type !== 'assistant' || source.agent !== agent || !pinned(source.model)
      || source.error !== undefined || source.retry !== undefined || source.finish !== 'tool-calls'
      || !Number.isSafeInteger(source.time?.completed) || !Array.isArray(source.content)
      || source.content.some(p => !['tool', 'reasoning', 'text'].includes(p.type))
      || assistant.content.some(p => !['tool-call', 'reasoning', 'text'].includes(p.type))) return false;
  const parts = source.content.filter(p => p.type === 'tool');
  const calls = assistant.content.filter(p => p.type === 'tool-call');
  const part = parts[0], call = calls[0];
  if (parts.length !== 1 || calls.length !== 1 || !validID(part.id)
      || !uniqueParts(raw, 'tool', part.id) || !uniqueParts(messages, 'tool-call', part.id)
      || !uniqueParts(messages, 'tool-result', part.id)
      || ![undefined, false].includes(part.executed) || part.name !== 'shell'
      || !Number.isSafeInteger(part.time?.ran) || !Number.isSafeInteger(part.time.completed)
      || part.time.ran > part.time.completed
      || !sameProvider(call, part) || !sameProvider(result, part)) return false;
  const { state } = part;
  return state.status === 'completed' && only(state, ['status', 'input', 'metadata', 'content'])
    && isDeepStrictEqual(state.metadata, { status: 'completed', exit: 1, truncated: false })
    && only(state.input, ['command', 'background', 'timeout'])
    && [undefined, false].includes(state.input.background)
    && (state.input.timeout === undefined || Number.isSafeInteger(state.input.timeout) && state.input.timeout >= 0)
    && isDeepStrictEqual(call.input, state.input) && isDeepStrictEqual(state.content, result.result.value);
}

function candidates(messages, start) {
  const edits = [];
  for (let i = start + 2; i < messages.length; i++) {
    const envelope = messages[i], assistant = messages[i - 1];
    if (envelope.role !== 'tool' || !Array.isArray(envelope.content) || envelope.content.length !== 1
        || assistant.role !== 'assistant' || !Array.isArray(assistant.content)
        || Object.keys(envelope).some(key => !['role', 'content'].includes(key) && envelope[key] !== undefined)) continue;
    const part = envelope.content[0], result = part.result;
    if (part.type !== 'tool-result' || part.name !== 'shell' || result?.type !== 'content'
        || !only(result, ['type', 'value']) || !Array.isArray(result.value) || result.value.length !== 2) continue;
    const [body, status] = result.value;
    if (body.type !== 'text' || !only(body, ['type', 'text'])
        || !isDeepStrictEqual(status, { type: 'text', text: exitText })) continue;
    const call = assistant.content.find(p => p.type === 'tool-call' && p.id === part.id);
    const copy = compact(call?.input?.command, body.text);
    if (copy === undefined) continue;
    if (edits.length === 4) return [];
    const projected = { ...part, result: { ...result, value: [{ ...body, text: copy }, status] } };
    const message = Object.create(Object.getPrototypeOf(envelope), {
      ...Object.getOwnPropertyDescriptors(envelope),
      content: { ...Object.getOwnPropertyDescriptor(envelope, 'content'), value: [projected] },
    });
    edits.push({ index: i, message });
  }
  return edits;
}

export default { id, setup: async api => {
  const root = api.options?.root;
  if (typeof root !== 'string' || !isAbsolute(root) || api.app?.version !== '2.2.5') return;
  try {
    if (await realpath(root) !== root || await realpath(entry) !== entry) return;
  } catch { return; }
  await api.session.hook('context', async event => {
    try {
      const messages = event.messages, sessionID = event.sessionID;
      if (!eligible(event) || !Array.isArray(messages) || messages.length > 512 || !hasFailure(messages)) return;
      const before = snapshot(messages);
      const start = messages.findLastIndex(m => m.role === 'user');
      if (start < 0 || !validID(messages[start].id)) return;
      const edits = candidates(messages, start);
      if (!edits.length) return;
      const trusted = await inventory(api, root);
      if (!trusted) return;
      const session = await api.session.get({ sessionID });
      if (session.id !== sessionID || session.location?.directory !== root || session.agent !== agent
          || session.parentID !== undefined || session.fork !== undefined || session.revert !== undefined
          || session.model !== undefined && !pinned(session.model)) return;
      const raw = await api.session.context({ sessionID });
      if (!Array.isArray(raw) || raw.length > 512) return;
      if (await inventory(api, root) !== trusted || !eligible(event) || sessionID !== event.sessionID) return;
      const after = snapshot(event.messages);
      if (before.length !== after.length || before.some((value, i) => !Object.is(value, after[i]))) return;
      snapshot(raw);
      const user = raw.findLast(m => m.type === 'user');
      if (!user || user.id !== messages[start].id || raw.filter(m => m.id === user.id).length !== 1
          || messages.filter(m => m.id === user.id).length !== 1
          || raw.slice(raw.lastIndexOf(user) + 1).some(m => m.type !== 'assistant')
          || edits.some(e => !verified(messages, raw, user, e.index))) return;
      const output = messages.slice();
      for (const edit of edits) output[edit.index] = edit.message;
      event.messages = output;
    } catch { /* Leave the live request untouched, including any intervening changes. */ }
  });
} };
