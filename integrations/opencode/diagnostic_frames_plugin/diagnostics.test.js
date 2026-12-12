import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { link, mkdir, mkdtemp, rename, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { compact, decode } from './frames.js';
import plugin from './plugin.js';

const command = 'python -m pytest -q tests/test_format.py';
const context = [
  '    def check_value(value):',
  '        settings = {"format": "plain", "prefix": "λ"}',
  '        expected = settings["prefix"] + str(value)',
  '        formatter = Formatter(settings)',
  '        actual = formatter.render(value)',
].join('\n');
const focus = '>       assert actual == expected';
const path = 'tests/helpers.py:18: AssertionError';
function report(count = 5, source = () => context) {
  const values = Array.from({ length: count }, (_, i) => i + 1);
  return [
    '.' + 'F'.repeat(count) + '                                      [100%]', '',
    '=============================== FAILURES ===============================',
    ...values.flatMap(i => [
      '____________________________ test_render[' + i + '] ____________________________', '',
      'value = ' + i, '',
      '    def test_render(value):', '>       check_value(value)', '',
      'tests/test_format.py:24:', '_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _',
      'value = ' + i, '', source(i), focus,
      "E       AssertionError: assert '😀" + i + "' == 'λ" + i + "'",
      "E         - λ" + i, "E         + 😀" + i, '', path,
    ]),
    '======================= short test summary info =======================',
    ...values.map(i => 'FAILED tests/test_format.py::test_render[' + i + '] - AssertionError: mismatch ' + i),
    count + ' failed, 1 passed in 0.04s', '',
  ].join('\n');
}
const text = report();

test('first diagnostic unchanged, only full repeated listings replaced, exact independent UTF-8 recovery', () => {
  const copy = compact(command, text);
  const marker = '[[same as lines 15-19 of this output]]';
  assert.equal(copy, text.split(context).map((chunk, i) =>
    (i === 0 ? '' : i === 1 ? context : marker) + chunk).join(''));
  assert.equal(copy, compact(command, text));
  assert.deepEqual(Buffer.from(decode(copy)), Buffer.from(text));
  assert.equal(copy.split(focus).length, 6);
  assert.equal(copy.split(path).length, 6);
  assert.equal(compact(command, copy), undefined);
});

test('different source, highlighted line and location are never partially copied', () => {
  const changed = context.replace('plain', 'other');
  const input = report(8, n => n === 2 ? changed : context)
    .replace(path + '\n____________________________ test_render[4]', 'tests/helpers.py:19: AssertionError\n____________________________ test_render[4]')
    .replace(focus + "\nE       AssertionError: assert '😀4", ">       assert expected == actual\nE       AssertionError: assert '😀4");
  const copy = compact('pytest -q --tb=long', input);
  assert.equal(decode(copy), input);
  assert.ok(copy.includes(changed));
  assert.equal(copy.split(context).length - 1, 3);
});

test('single frame reports and command spellings with explicit quiet mode', () => {
  const input = text.replace(/value = \d+\n\n    def test_render[^]*?_ _ _.*\n/g, '')
    .replaceAll(path, 'tests/test_format.py:24: AssertionError');
  for (const cmd of ['pytest -q', 'python3 -B -m pytest tests -q --color=no', 'python -B -m pytest -q -p no:cacheprovider', command]) {
    assert.equal(decode(compact(cmd, input)), input);
  }
});

const filtered = text.replace('1 passed in', '1 passed, 37 deselected in');
const selected = "python3 -B -m pytest -q tests/test_format.py -k 'render and (plain or not html)' -m \"not slow\"";

test('filtered runs with repeated targets preserve every unique line and the full UTF-8 summary', () => {
  const allFailed = filtered.replace('.FFFFF', 'FFFFF').replace('1 passed, ', '');
  for (const cmd of [
    selected, 'pytest -k render -q tests/test_format.py tests/test_other.py',
    'pytest -q  -m unit --no-header --disable-warnings tests tests',
    'pytest -q ./tests/test_format.py::test_render ./tests/test_format.py::test_render -k "not (html or xml)"',
    "pytest -q 'tests/test_format.py::test_render[1]' tests/test_format.py::test_render -m 'unit or integration'",
  ]) {
    for (const input of [text, filtered, allFailed]) {
      const copy = compact(cmd, input);
      assert.ok(copy?.includes('[[same as lines '), cmd);
      assert.deepEqual(Buffer.from(decode(copy)), Buffer.from(input));
      const boundary = input.indexOf('____________________________ test_render[2]');
      assert.ok(copy.startsWith(input.slice(0, boundary)));
      assert.ok(copy.endsWith(input.slice(input.indexOf('======================= short'))));
      for (const line of input.split('\n')) assert.ok(copy.split('\n').includes(line));
    }
  }
});

test('no shell syntax, ambiguous selectors, capture switches or unrecognized options', () => {
  for (const arg of [
    '-k', '-m -q', '-k ""', "-k 'x", '-k "x"y', '-k "x""y"', '-k "x or"', '-k "x y"',
    '-m "(a and b"', '-m "()"', '-k "a) or b"', '-k "not"', '-k "x + y"', '-m "foo(key=1)"',
    '-k "foo && bar"', '-k "foo; bar"', '-k "foo | bar"', "-m 'x > out'", '-k "$name"', '-m "$(date)"',
    "-k 'a`date`'", '-k "a\\b"', '-k x\\ y', '-k "x\ny"', '-m fast -m other', '-k x -k y',
    '-k x || true', '-k x &', '-k x 2>&1', '-k x # more', '-k x --capture=no', '-s', '--unknown',
    'tests/test_format.py::test_render[1]', 'tests/*.py', 'PYTEST_ADDOPTS=-x', 'tests/a.py;echo',
  ]) assert.equal(compact('pytest -q ' + arg, filtered), undefined, arg);
  assert.equal(compact('ENV=value ' + selected, filtered), undefined);
});

test('complete filtered reports require consistent file, node, order, progress and totals', () => {
  for (const input of [
    filtered.replace('FAILED tests/', 'FAILED other/'),
    filtered.replace('FAILED tests/test_format.py::test_render[1]', 'FAILED tests/test_format.py::test_other[1]'),
    filtered.replace('test_render[1] -', 'test_render[2] -'),
    filtered.replace('AssertionError: mismatch', 'RuntimeError: unexpected'),
    filtered.replace('5 failed', '6 failed'), filtered.replace('1 passed, ', ''),
    filtered.replace('37 deselected', '0 deselected'), filtered.replace('37 deselected', '37 skipped'),
    filtered.replace('37 deselected', '37 deselected, 2 deselected'), filtered.replace('37 deselected', 'deselected'),
    filtered.replace('37 deselected', '1 warning, 37 deselected'), filtered.replace('0.04s', '0.04s extra'),
    filtered.replace(path, path + '\n----------------------- Captured stdout call -----------------------\nlog'),
    filtered.replace('value = 2', 'Captured stderr call'), filtered.replace('100%', '99%'),
  ]) assert.equal(compact(selected, input), undefined);
});

test('ordinary progress dots and no blank line after progress keep correct reference offsets', () => {
  const input = text.replace('.FFFFF', '....FFFFF').replace('1 passed', '4 passed').replace(']\n\n=', ']\n=');
  const copy = compact(command, input);
  assert.ok(copy.includes('[[same as lines 14-18 of this output]]'));
  assert.equal(decode(copy), input);
});

test('unknown or composite commands do not select a parser', () => {
  for (const cmd of ['pytest', 'pytest -qq', 'pytest -q; echo ok', 'pytest -q && true', 'pytest -q | cat',
    'cd tests && pytest -q', 'pytest -q\nfalse', 'pytest -q $(echo x)', 'echo pytest -q', 'pytest -q > out',
    'pytest -q --tb=short', 'python -m unittest', 'pytest -q -q', 'pytest -q # note', 'pytest -q '])
    assert.equal(compact(cmd, text), undefined, cmd);
});

test('reject incomplete, ambiguous, mixed, unsafe, oversized and uneconomic outputs', () => {
  for (const input of [
    report(1), report(2), report(5, i => context + i), report(5, () => '    foo\n    bar'),
    report(4, () => '    ' + ' '.repeat(300) + 'a\n    b'),
    text.slice(0, -1), text + 'oops\n', text.replace('5 failed', '4 failed'), text.replace('.FFFFF', '.FFFF'),
    text.replace('test_render[2]', 'test_render[1]'), text.replace('FAILED tests/', 'ERROR tests/'),
    text.replace('tests/test_format.py:24:', 'worker interleaved'), text.replace(path, 'AssertionError'),
    text.replace('value = 2', '[[same as lines 1-3 of this output]]'),
    ...['\r', '\x1b', '\0', '\uFFFD', '\uDFFF', '\u202e', '\u2028', '...', '[output truncated]'].map(c => text.replace('😀', c)),
    report(65), report(5, () => context.repeat(60)), report(5, () => context + '\n    x'.repeat(500)),
    text.replace('λ', 'x'.repeat(2050)),
  ]) assert.equal(compact(command, input), undefined);
});

test('decoder rejects malformed, embedded, forward, nested and unbounded references', () => {
  const ref = range => '[[same as lines ' + range + ' of this output]]\n';
  for (const example of [ref('1-1'), 'a\n' + ref('1-1'), '    a\n' + ref('1-1') + ref('2-2'),
    '    a\n' + ref('1-1').repeat(129), '    a\n' + 'x' + ref('1-1'),
    '    a\n' + ref('1-1').replace('output', 'another result'),
    '    a\n'.repeat(100) + ref('1-100').repeat(21), '    a\n' + ref('0-1'),
    '    a\n' + ref('2-1'), '    a\n' + ref('01-1'),
    '    ' + 'a'.repeat(1500) + '\n' + ref('1-1').repeat(40),
  ]) assert.equal(decode(example), undefined);
});

const root = fileURLToPath(new URL('.', import.meta.url)).slice(0, -1);
const model = { providerID: 'openai', id: 'gpt-6.1-sol', variant: 'high' };
const agent = 'rust_tools';
const sessionID = 'ses_fixture';
function fixture() {
  const session = { id: sessionID, location: { directory: root }, agent, model };
  const inventory = [
    { id: 'opencode.tool.shell', source: { type: 'builtin' }, state: { status: 'active' } },
    { id: plugin.id, source: { type: 'local', path: root }, state: { status: 'active' } },
  ];
  const state = { status: 'completed', input: { command }, metadata: { exit: 1, status: 'completed', truncated: false },
    content: [{ type: 'text', text }, { type: 'text', text: 'Exited with code 1' }] };
  const part = { id: 'call_1', type: 'tool', name: 'shell', executed: false, state,
    time: { created: 1, ran: 2, completed: 3 }, native: { itemId: 'fc_1' } };
  const raw = [{ type: 'user', id: 'msg_1', text: 'check' }, { type: 'assistant', id: 'msg_2',
    content: [part], model, agent, finish: 'tool-calls', time: { completed: 4 } }];
  const common = { id: part.id, name: part.name, providerExecuted: false, providerMetadata: { openai: { itemId: 'fc_1' } } };
  const call = { ...common, type: 'tool-call', input: { command } };
  const result = { ...common, type: 'tool-result', namespace: undefined, cache: undefined, metadata: undefined,
    result: { type: 'content', value: structuredClone(state.content) } };
  const event = { sessionID, agent, model, tools: { shell: { input: {} }, cami_code_code_get: { input: {} } },
    options: {}, messages: [
      { role: 'user', id: 'msg_1', content: [{ type: 'text', text: 'check' }] },
      { role: 'assistant', id: 'msg_2', content: [{ type: 'reasoning', text: 'check' }, call] },
      { role: 'tool', content: [result] },
    ] };
  let callback;
  const api = { options: { root }, app: { version: '2.2.5' }, plugin: { list: async () => ({ location: session.location, data: inventory }) },
    session: {
      hook: async (name, fn) => { assert.equal(name, 'context'); assert.equal(callback, undefined); callback = fn; },
      get: async args => args.sessionID === sessionID ? session : undefined,
      context: async args => args.sessionID === sessionID ? raw : undefined,
    } };
  return { api, event, session, inventory, state, part, call, result, raw, async run(enabled = true) {
    if (!enabled) delete api.options;
    await plugin.setup(api);
    await callback?.(event);
    return callback;
  } };
}

test('explicit opt-in only, stable projection for each request with no changes to originals or call IDs', async () => {
  assert.equal(await fixture().run(false), undefined);
  const f = fixture();
  class Envelope {}
  Object.defineProperty(Envelope.prototype, '~effect/Schema/Class/LLM.Message', { get() { throw Error('brand'); } });
  const original = f.event.messages;
  Object.setPrototypeOf(original[2], Envelope.prototype);
  const initial = structuredClone({ original, raw: f.raw, tools: f.event.tools });
  const callback = await f.run();
  const copy = f.event.messages;
  assert.notEqual(copy, original);
  assert.ok(copy[2] instanceof Envelope);
  assert.equal(copy[0], original[0]);
  assert.equal(copy[1], original[1]);
  assert.equal(copy[2].content[0].result.value[1], f.result.result.value[1]);
  assert.equal(copy[2].content[0].id, f.call.id);
  assert.equal(decode(copy[2].content[0].result.value[0].text), text);
  assert.deepEqual(structuredClone({ original, raw: f.raw, tools: f.event.tools }), initial);
  f.event.messages = original;
  await callback(f.event);
  assert.deepEqual(f.event.messages, copy);
});

test('every unsupported binding, shape, state or mismatch keeps the actual request', async () => {
  for (const change of [
    f => f.api.app.version = '2.2.6', f => f.api.options.root = '.', f => f.inventory[1].source.path += 'x',
    f => f.inventory.push({ ...f.inventory[1], id: 'other' }), f => f.inventory[0].state.status = 'failed',
    f => f.inventory.shift(), f => f.inventory.push(f.inventory[1]), f => f.session.location.directory = '/',
    f => f.session.id += 'x', f => f.event.sessionID += 'x', f => f.session.parentID = 'ses_other',
    f => f.session.agent = 'other', f => f.event.agent = 'other', f => f.event.options.truncation = 'auto',
    f => f.event.model = { ...model, id: 'other' }, f => delete f.event.tools.shell,
    f => f.event.tools.cami_code_code_history = {}, f => delete f.event.tools.cami_code_code_get,
    f => f.raw[1].agent = 'other', f => f.raw[1].error = {}, f => f.raw[1].finish = 'error',
    f => f.raw.push({ type: 'idle' }), f => f.raw.push(f.raw[1]), f => f.raw[0].id += 'x',
    f => f.raw[1].content.push({ ...f.part, id: 'call_else' }), f => f.event.messages.push(f.event.messages[2]),
    f => f.event.messages[1].id += 'x', f => f.call.name = 'other', f => f.call.input.command = 'pytest -q',
    f => f.event.messages[1].content.push(f.call), f => f.result.id += 'x', f => f.result.namespace = 'mcp',
    f => f.result.providerMetadata = {}, f => f.part.executed = true, f => delete f.part.time.completed,
    f => f.part.time.ran = 4, f => f.result.result.redacted = true, f => f.result.metadata = { changed: true },
    f => f.event.messages[2].id = 'extra', f => f.result.isError = true, f => f.result.result.value[0].annotation = 'extra',
    f => f.state.status = 'error', f => f.state.metadata.status = 'running', f => f.state.metadata.signal = 'TERM',
    f => f.state.metadata.timeout = true, f => f.state.metadata.truncated = true,
    f => delete f.state.metadata.truncated, f => f.state.metadata.exit = 0, f => f.state.metadata.shellID = 'bg',
    f => f.call.input.background = f.state.input.background = true, f => f.state.content[0].text += 'x',
    f => f.result.result.value.push({ type: 'file' }), f => f.result.result.value[1].text = 'Exited with code 0',
    f => f.state.content[0].text = f.result.result.value[0].text = 'partial',
    f => f.event.messages[0].toJSON = () => '', f => f.event.messages[0].cycle = f.event.messages,
    f => f.api.session.context = async () => { throw Error('unavailable'); },
    f => f.api.plugin.list = async () => { throw Error('unavailable'); },
  ]) {
    const f = fixture();
    change(f);
    const original = f.event.messages;
    await f.run();
    assert.equal(f.event.messages, original, String(change));
  }
});

test('redaction, replacement and inventory races during preparation never publish a stale copy', async () => {
  for (const change of [
    f => f.event.messages = [], f => f.event.messages[0].content[0].text = 'redacted',
    f => f.inventory.reverse(), f => f.event.sessionID += 'x', f => f.result.result.value[0].text = 'redacted',
  ]) {
    const f = fixture();
    let live;
    f.api.session.context = async () => { change(f); live = f.event.messages; return f.raw; };
    await f.run();
    assert.equal(f.event.messages, live);
  }
});

test('two results are independently reversible, even when both refer to the same line numbers', async () => {
  const f = fixture();
  const second = fixture();
  const other = report(5, () => context.replace('plain', 'another'));
  second.state.content[0].text = second.result.result.value[0].text = other;
  second.raw[1].id = second.event.messages[1].id = 'msg_3';
  second.part.id = second.call.id = second.result.id = 'call_2';
  f.raw.push(second.raw[1]);
  f.event.messages.push(...second.event.messages.slice(1));
  const original = f.event.messages;
  await f.run();
  for (const [index, input] of [[2, text], [4, other]]) {
    const value = f.event.messages[index].content[0].result.value[0].text;
    assert.notEqual(value, input);
    assert.equal(decode(value), input);
    assert.equal(original[index].content[0].result.value[0].text, input);
  }
  const callback = await fixture().run();
  const unrelated = fixture();
  unrelated.state.content[0].text = unrelated.result.result.value[0].text = report(1);
  const untouched = unrelated.event.messages;
  await callback(unrelated.event);
  assert.equal(unrelated.event.messages, untouched);
});

test('out-of-scope exchanges remain identical, and a competing call makes the entire group ineligible', async () => {
  const f = fixture();
  const prior = { role: 'user', id: 'msg_0', content: [{ type: 'text', text: 'earlier request' }] };
  f.event.messages.unshift(prior);
  f.raw.unshift({ type: 'user', id: 'msg_0', text: 'earlier request' });
  const original = f.event.messages;
  const callback = await f.run();
  assert.notEqual(f.event.messages, original);
  assert.equal(f.event.messages[0], prior);
  f.event.messages = original;
  f.event.messages[2].content.push({ ...f.call, id: 'call_parallel' });
  await callback(f.event);
  assert.equal(f.event.messages, original);
});

test('marker bytes count toward the minimum saving and non-failures trigger no API reads', async () => {
  const block = '    ' + 'x+'.repeat(65) + '\n    ' + 'y+'.repeat(65);
  assert.ok(Buffer.byteLength(block) > 256);
  assert.equal(compact(command, report(2, () => block)), undefined);
  const f = fixture();
  let reads = 0;
  f.api.plugin.list = async () => { reads++; };
  f.result.result.value[1].text = 'Exited with code 0';
  Object.defineProperty(f.result.result.value[0], 'text', { get() { reads++; return text; } });
  const original = f.event.messages;
  await f.run();
  assert.equal(f.event.messages, original);
  assert.equal(reads, 0);
});
