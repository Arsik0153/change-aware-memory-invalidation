import test from 'node:test';
import assert from 'node:assert/strict';
import { copyFile, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createContextPlugin } from '../integrations/opencode/context_plugin/plugin.js';

const tokenizer = 'o200k_base', countRuntime = 'a'.repeat(64);
const selection = { packet: 'source packet', snapshot: 'one', sources: [], audit: { tokenizer }, countRuntime };
const answer = { schema: 'cami-token-pairs/1', tokenizer, countRuntime, counts: [{ before: 100, after: 1 }] };
const line = 'return value + 1 '.repeat(12);
function read(id, lines) {
  const value = `Read file a.py, lines 1-${lines.length}\n` + lines.map((s, i) => `${i + 1}: ${s}`).join('\n');
  return [
    { role: 'assistant', content: [{ type: 'tool-call', name: 'read', id, input: { path: 'a.py' } }] },
    { role: 'tool', content: [{ type: 'tool-result', name: 'read', id, result: { type: 'text', value } }] },
  ];
}
const duplicate = (text = line) => [...read('one', [text]), ...read('two', [text])];

async function setup(bridge) {
  let hook, audit;
  const profile = { schema: 'cami-native-context/1', sessionID: 'ses_fixture', activation: 'one',
    workspace: process.cwd(), state: '/tmp/state', task: 'Fix fixture', budget: 1800,
    auditFile: '/tmp/audit', mode: 'incremental', model: 'openai/gpt-6.1-sol#high' };
  await createContextPlugin({ bridge, resolveProfile: () => profile, report: async (_, a) => { audit = a; } })
    .setup({ session: { hook: async (_, fn) => { hook = fn; } } });
  async function run(messages = duplicate(), status = 'projected') {
    const event = { sessionID: profile.sessionID, messages, options: {},
      model: { providerID: 'openai', id: 'gpt-6.1-sol', variant: 'high' } };
    audit = undefined;
    await hook(event);
    assert.equal(audit.status, status);
    if (status === 'failed-open') assert.equal(event.messages, messages);
    return { messages: event.messages, audit };
  }
  return { profile, run };
}

// Exercise the production subprocess path with scripted, offline replies.
async function fixture(t) {
  const dir = await mkdtemp(path.join(tmpdir(), 'cami-count-'));
  const previous = process.env.CAMI_CONTEXT_PYTHON;
  t.after(async () => {
    if (previous === undefined) delete process.env.CAMI_CONTEXT_PYTHON;
    else process.env.CAMI_CONTEXT_PYTHON = previous;
    await rm(dir, { recursive: true, force: true });
  });
  const reply = (op, value) => writeFile(path.join(dir, op), JSON.stringify(value));
  const calls = async () => (await readFile(path.join(dir, 'calls'), 'utf8')).trim().split('\n');
  const python = path.join(dir, 'python');
  await writeFile(python, `#!/bin/sh
cd "\${0%/*}" || exit 1
IFS= read -r input
case "$input" in
  '{"op":"select",'*) op=select ;;
  '{"op":"count",'*) op=count ;;
  *) exit 1 ;;
esac
echo "$op" >> calls
cat "$op"
`, { mode: 0o700 });
  process.env.CAMI_CONTEXT_PYTHON = python;
  await reply('select', selection);
  await reply('count', answer);
  return { ...await setup(), reply, calls, dir };
}

test('reuse counts only, recheck witnesses and bytes, and respect the input bound', async t => {
  const { run, calls } = await fixture(t);
  const first = await run(), repeat = await run();
  assert.equal(first.audit.removals.length, 1);
  assert.deepEqual(repeat.messages, first.messages);
  assert.deepEqual(await calls(), ['select', 'count', 'select']);
  const compacted = await run(repeat.messages.filter(m => m.content[0].id === 'two'));
  assert.equal(compacted.audit.removals.length, 0);
  assert.equal(compacted.messages.find(m => m.role === 'tool').content[0].result.value,
    read('two', [line])[1].content[0].result.value);
  for (let i = 0; i < 2; i++) assert.equal((await run(duplicate('x'))).audit.removals.length, 0);
  await run(duplicate('漢'.repeat(1_400_000)), 'failed-open');
  assert.deepEqual(await calls(), ['select', 'count', 'select', 'select', 'select', 'count', 'select', 'select']);
});

test('both sides of the pair, session, activation, task and plugin instance isolate reuse', async t => {
  const { run, calls, profile } = await fixture(t);
  await run();
  await run(duplicate(line + ' '));
  await run([...read('one', [line]), ...read('two', [line, line])]);
  await run([...read('one', [line, line]), ...read('two', [line, line])]); // same before, different after
  profile.sessionID = 'ses_other';
  await run();
  profile.activation = 'two';
  await run();
  profile.task += ' again';
  await run();
  await (await setup()).run();
  assert.deepEqual(await calls(), Array(8).fill(['select', 'count']).flat());
});

test('the entire ordered batch must match, even for the same set of reads', async t => {
  const { run, calls, reply } = await fixture(t);
  const pair = answer.counts[0], loss = { before: 1, after: 2 };
  const history = reversed => [...read('one', [line, line]),
    ...read('two', reversed ? [line, line] : [line]), ...read('three', reversed ? [line] : [line, line])];
  await reply('count', { ...answer, counts: [pair, loss] });
  assert.equal((await run(history(false))).audit.removals[0].last, 1);
  await reply('count', { ...answer, counts: [loss, pair] });
  assert.equal((await run(history(true))).audit.removals[0].last, 1);
  assert.equal((await run(history(false))).audit.removals[0].last, 1);
  assert.deepEqual(await calls(), ['select', 'count', 'select', 'count', 'select']);
});

test('a count hit never masks changed current source or a different interpreter', async t => {
  const { run, calls, reply, dir } = await fixture(t);
  await run();
  await reply('select', { ...selection, snapshot: 'two', packet: 'updated source' });
  const updated = await run();
  assert.equal(updated.messages.at(-1).content[0].text, 'updated source');
  assert.equal(updated.audit.sourceUpdate, 'full-fallback');
  await run();
  assert.deepEqual(await calls(), ['select', 'count', 'select', 'count', 'select']);
  const replacement = path.join(dir, 'other-python');
  await copyFile(process.env.CAMI_CONTEXT_PYTHON, replacement);
  process.env.CAMI_CONTEXT_PYTHON = replacement;
  await run();
  assert.deepEqual((await calls()).slice(-3), ['select', 'count', 'count']);
});

test('eight-entry limit evicts old batches and a fresh selection must confirm the runtime', async t => {
  const { run, calls, reply } = await fixture(t);
  await run();
  for (let i = 0; i < 8; i++) await run(duplicate(line + i));
  await run();
  await run(); // hit
  await reply('select', { ...selection, countRuntime: null });
  await run();
  await reply('select', { ...selection, countRuntime: 'b'.repeat(64) });
  await run(duplicate(), 'failed-open');
  await reply('count', { ...answer, countRuntime: 'b'.repeat(64) });
  await run();
  await run(); // hit on the new runtime
  assert.equal((await calls()).filter(op => op === 'count').length, 13);
});

test('failed, dropped, mismatched and malformed results never poison a retry', async t => {
  const { run, calls, reply, dir } = await fixture(t);
  for (const bad of [{ schema: 'bad' }, { tokenizer: 'other' }, { countRuntime: undefined },
    { counts: [] }, { counts: [null] }, { counts: [{ before: -1, after: 1 }] },
    { counts: [{ before: 2, after: 1.5 }] }, { counts: [{ before: 2 ** 53, after: 1 }] }]) {
    await reply('count', { ...answer, ...bad });
    await run(duplicate(), 'failed-open');
  }
  await writeFile(path.join(dir, 'count'), '');
  await run(duplicate(), 'failed-open');
  await rm(path.join(dir, 'count'));
  await run(duplicate(), 'failed-open');
  await reply('count', answer);
  await run();
  await run();
  assert.equal((await calls()).filter(op => op === 'count').length, 11);
  await rm(path.join(dir, 'select'));
  await run(duplicate(), 'failed-open');
});

test('even a pinned-looking injected bridge can change its answer, delay or reject', async () => {
  let attempts = 0;
  const { run } = await setup(async request => {
    if (request.op === 'select') return selection;
    await new Promise(resolve => setTimeout(resolve, 5));
    attempts++;
    if (attempts === 2) throw new Error('dropped');
    if (attempts === 3) return { ...answer, counts: [{ before: 1, after: 2 }] };
    return answer;
  });
  assert.equal((await run()).audit.removals.length, 1);
  await run(duplicate(), 'failed-open');
  assert.equal((await run()).audit.removals.length, 0);
  assert.equal((await run()).audit.removals.length, 1);
  assert.equal(attempts, 4);
});
