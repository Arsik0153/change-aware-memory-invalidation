import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { activeFirstTurn, prepareProjection, project } from './projection.js';

const FRAME = 8 * 1024 * 1024;
function fixture(text = 'line 1\r\nline 2 λ😀') {
  const tool = { name: 'cami_code_code_read', id: 'call_1' };
  const input = { files: [{ path: 'example.py' }] };
  const raw = [
    { type: 'user', id: 'msg_user', text: 'Read this file' },
    { type: 'assistant', id: 'msg_tool', finish: 'tool-calls', time: { completed: 2 },
      content: [{ type: 'tool', ...tool, executed: false, time: { completed: 2 },
        state: { status: 'completed', input, content: [{ type: 'text', text }] } }] },
  ];
  const messages = [
    { role: 'user', id: 'msg_user', content: [{ type: 'text', text: raw[0].text }] },
    { role: 'assistant', id: 'msg_tool', content: [{ type: 'tool-call', ...tool, input, providerExecuted: false }] },
    { role: 'tool', content: [{ type: 'tool-result', ...tool, result: { type: 'text', value: text }, providerExecuted: false }] },
  ];
  return { session_id: 'ses_fixture', raw, messages, events: [] };
}

test('ordinary first tool step and supported producer envelopes can use the user prefix', () => {
  const request = fixture();
  assert.equal(activeFirstTurn(request, FRAME), true);
  class Message { constructor(value) { Object.assign(this, value); } }
  Object.defineProperty(Message.prototype, '~effect/Schema/Class/LLM.Message', { get() { throw Error('brand'); } });
  request.messages = request.messages.map(value => new Message(value));
  request.messages[1].options = undefined;
  request.messages[2].content[0].namespace = undefined;
  assert.equal(activeFirstTurn(request, FRAME), true);
  Message.prototype.toJSON = () => { throw Error('serializer'); };
  assert.equal(activeFirstTurn(request, FRAME), false);
});

test('only the exact Rust no-op may be accepted from the prefix', async () => {
  const request = fixture('a'.repeat(16384));
  const original = structuredClone(request);
  const audit = { status: 'no-op', reason: 'no closed previous user turn', raw_history_modified: false, budget_bytes: 16384 };
  for (const response of [audit, { status: 'projected' }, { ...audit, reason: 'other' }, undefined]) {
    const calls = [];
    const full = { audit: { status: 'no-op', reason: 'full request' }, messages: request.messages };
    const client = { prepare: async value => {
      calls.push(value);
      return value === request ? full : { audit: response, messages: [request.messages[0]] };
    } };
    const result = await prepareProjection(client, request, FRAME);
    assert.deepEqual(calls[0], { ...request, raw: [request.raw[0]], messages: [request.messages[0]] });
    if (response === audit) {
      assert.equal(calls.length, 1);
      assert.equal(result.audit, audit);
    } else {
      assert.equal(calls.length, 2);
      assert.equal(calls[1], request);
      assert.equal(result, full);
    }
    assert.deepEqual(request, original);
  }
});

test('send the full context on any boundary, event, drop or unknown shape', () => {
  for (const change of [
    r => r.events.push({ type: 'session.execution.failed' }),
    r => r.events.push({ type: 'session.execution.succeeded' }),
    r => r.events.push({ conflicting: true }),
    r => r.raw.unshift({ type: 'idle' }),
    r => { r.raw[0].metadata = { background: true }; },
    r => { r.raw[1].metadata = { background: true }; },
    r => { r.raw[1].type = 'compaction'; },
    r => { r.raw[1].type = 'user'; },
    r => { r.raw[1].type = 'synthetic'; },
    r => { r.raw[1].type = 'unexpected'; },
    r => { r.raw[1].content[0].state.content = { 0: { type: 'text', text: r.messages[2].content[0].result.value } }; },
    r => { r.raw[1].content[0].state.status = 'running'; },
    r => { r.raw[1].content[0].type = 'unknown'; },
    r => { r.raw[1].id = r.messages[1].id = r.raw[0].id; },
    r => { r.messages[1].role = 'system'; },
    r => { r.messages[2].content[0].result.value = 'redacted'; },
    r => r.messages.shift(),
    r => r.messages.pop(),
    r => { r.messages = []; },
    r => { r.raw = Array(4097).fill(r.raw[0]); },
    r => { r.messages = Array(4097).fill(r.messages[0]); },
  ]) {
    const request = fixture();
    change(request);
    assert.equal(activeFirstTurn(request, FRAME), false, String(change));
  }
});

test('preflight does not run conversions or accessors, or admit invalid wire data', () => {
  const fail = () => { throw Error('unexpected access'); };
  for (const attachment of [
    new Uint8Array([0]), new Proxy({}, { get: fail, ownKeys: fail }), { toJSON: fail },
    Object.setPrototypeOf(Object(1n), null), ...(JSON.rawJSON ? [JSON.rawJSON('1e9999')] : []),
    { get hidden() { return fail(); } }, Array(1), 1n, NaN, '\ud800', { ['\udfff']: true },
    Array.from({ length: 130 }).reduce(value => [value], 0),
  ]) {
    const request = fixture();
    request.raw[1].attachment = attachment;
    assert.equal(activeFirstTurn(request, FRAME), false);
  }
  const request = fixture();
  request.raw[1].attachment = request.raw;
  assert.equal(activeFirstTurn(request, FRAME), false);
});

test('count both copies, JSON escapes and UTF-8 bytes against the original frame limit', () => {
  for (const text of ['😀', '\0', '\\', '"', '\n', 'λ']) {
    const request = fixture(text.repeat(4096));
    const bytes = Buffer.byteLength(JSON.stringify({ ...request, id: 1 }) + '\n');
    assert.equal(activeFirstTurn(request, bytes - 1), false);
    assert.equal(activeFirstTurn(request, FRAME), true);
  }
});

// Optional local integration check against a release binary, without OpenCode.
const binary = process.env.CAMI_RETENTION_TEST_BINARY;
if (binary) test('Rust gives the same first-turn audit and still projects a closed exchange', async () => {
  const dir = await mkdtemp(path.join(tmpdir(), 'cami-first-turn-'));
  const root = path.join(dir, 'workspace');
  const args = ['--root', root, '--history-root', path.join(dir, 'history'), '--retention-stdio'];
  const client = { prepare(request) {
    const input = JSON.stringify({ ...request, id: 1 }) + '\n';
    const child = spawnSync(binary, args, { input, encoding: 'utf8' });
    assert.equal(child.status, 0, child.stderr);
    return JSON.parse(child.stdout).result;
  } };
  try {
    await mkdir(root);
    const request = fixture('λ\r\n'.repeat(8192));
    const first = await prepareProjection(client, request, FRAME);
    assert.deepEqual(first.audit, client.prepare(request).audit);
    assert.equal(first.audit.reason, 'no closed previous user turn');
    assert.equal(project(request.messages, first), request.messages);

    const sessionID = request.session_id;
    request.raw.push(
      { type: 'assistant', id: 'msg_stop', finish: 'stop', time: { completed: 3 }, content: [{ type: 'text', text: 'Done' }] },
      { type: 'idle', id: 'msg_idle', outcome: 'succeeded', time: { created: 4 } },
      { type: 'user', id: 'msg_next', text: 'Next task' });
    request.messages.push(
      { role: 'assistant', id: 'msg_stop', content: [{ type: 'text', text: 'Done' }] },
      { role: 'user', id: 'msg_next', content: [{ type: 'text', text: 'Next task' }] });
    request.events.push({ type: 'session.execution.succeeded', id: 'evt_idle', created: 4,
      data: { sessionID }, durable: { aggregateID: sessionID, seq: 1 } });
    const next = await prepareProjection(client, request, FRAME);
    assert.deepEqual(next, client.prepare(request));
    assert.equal(next.audit.status, 'projected');
    const output = project(request.messages, next);
    assert.equal(output[0], request.messages[0]);
    assert.equal(output.at(-1), request.messages.at(-1));
    assert.ok(output[1].content[0].text.includes(next.audit.archive_refs[0]));
    request.messages.shift();
    const dropped = await prepareProjection(client, request, FRAME);
    assert.equal(dropped.audit.reason, 'protected message not retained');
    assert.equal(project(request.messages, dropped), request.messages);
  } finally { await rm(dir, { recursive: true, force: true }); }
});
