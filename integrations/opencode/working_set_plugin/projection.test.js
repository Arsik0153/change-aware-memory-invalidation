import assert from 'node:assert/strict';
import { test } from 'node:test';
import { project } from './projection.js';
test('no-op and failed-open preserve the actual original array and typed protected contents', () => {
  const original = [{ role: 'user', content: new Uint8Array([0, 255]), url: new URL('https://example.invalid/') }];
  for (const status of ['no-op', 'failed-open']) assert.equal(project(original, { audit: { status }, messages: JSON.parse(JSON.stringify(original)) }), original);
});
test('projected whole exchanges preserve untouched JS references and typed attachments', () => {
  const old = [{ role: 'assistant', content: [] }, { role: 'tool', content: [] }];
  const protectedMessage = { role: 'user', attachment: new Uint8Array([10, 0, 255]), url: new URL('https://example.invalid/') };
  const receipt = { role: 'user', content: [{ type: 'text', text: 'Archive receipt' }] };
  const original = [...old, protectedMessage];
  const sorted = value => Array.isArray(value) ? value.map(sorted) : value && typeof value === 'object'
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])])) : value;
  const result = { audit: { status: 'projected' }, replacements: [{ start: 0, end: 2, receipt }], messages: sorted(JSON.parse(JSON.stringify([receipt, protectedMessage]))) };
  const output = project(original, result);
  assert.equal(output[1], protectedMessage); assert.equal(output[1].attachment, protectedMessage.attachment);
  assert.equal(output[1].url, protectedMessage.url);
  assert.equal(original[0], old[0]);
});
test('opaque selected group never enters a JSON-only archive', () => {
  const old = [{ role: 'tool', bytes: new Uint8Array([10, 0, 255]) }];
  const receipt = { role: 'user', content: [] };
  assert.throws(() => project(old, { audit: { status: 'projected' }, replacements: [{ start: 0, end: 1, receipt }], messages: [receipt] }), /unsafe/);
});
test('known undefined producer optionals have no serialized value; undefined arguments remain opaque', () => {
  const old = [{ role: 'assistant', metadata: undefined, content: [{ type: 'tool-call', input: { path: 'source.py' } }] },
    { role: 'tool', content: [{ type: 'tool-result', namespace: undefined, cache: undefined, metadata: undefined }] }];
  const receipt = { role: 'user', content: [] };
  const result = { audit: { status: 'projected' }, replacements: [{ start: 0, end: 2, receipt }], messages: [receipt] };
  assert.deepEqual(project(old, result), [receipt]);
  old[0].content[0].input.unknown = undefined;
  assert.throws(() => project(old, result), /unsafe/);
  delete old[0].content[0].input.unknown;
  old[0].content[0].input.nested = { role: 'tool', metadata: undefined };
  assert.throws(() => project(old, result), /unsafe/);
  old[0].content[0].input.nested = { type: 'tool-result', cache: undefined };
  assert.throws(() => project(old, result), /unsafe/);
});
test('supported producer schema envelopes work; serializers and nested classes remain opaque', () => {
  class SchemaMessage { toString() { return 'LLM.Message'; } }
  Object.defineProperty(SchemaMessage.prototype, '~effect/Schema/Class/LLM.Message', { get() { throw Error('brand getter must not run'); } });
  class Envelope extends SchemaMessage { constructor(value) { super(); Object.assign(this, value); } }
  const old = [new Envelope({ role: 'assistant', content: [{ type: 'tool-call', input: { path: 'source.py' } }] })];
  const receipt = { role: 'user', content: [] };
  const result = { audit: { status: 'projected' }, replacements: [{ start: 0, end: 1, receipt }], messages: [receipt] };
  assert.deepEqual(project(old, result), [receipt]);
  old[0].content[0].input.nested = new Envelope({ path: 'source.py' });
  assert.throws(() => project(old, result), /unsafe/);
  class Serializer extends Envelope { toJSON() { return {}; } }
  assert.throws(() => project([new Serializer({ role: 'assistant', content: [] })], result), /unsafe/);
});
