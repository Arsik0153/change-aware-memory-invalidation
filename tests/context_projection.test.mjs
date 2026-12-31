import test from 'node:test';
import assert from 'node:assert/strict';
import { projectContext } from '../integrations/opencode/context_plugin/projection.js';

const workspace = '/workspace';
const countPairs = async pairs => pairs.map(({ before, after }) => ({ before: Buffer.byteLength(before), after: Buffer.byteLength(after) }));
const options = { workspace, countPairs };
const line = number => `def selected_${number}(argument): return argument + '${'source'.repeat(30)}'`;
function read(id, file, first, texts, extra = {}) {
  return [
    { role: 'assistant', content: [{ type: 'tool-call', id, name: 'read', input: { path: file }, private: 'call-field' }] },
    { role: 'tool', content: [{ type: 'tool-result', id, name: 'read', private: 'result-field', result: { type: 'text', value: `Read file ${file}, lines ${first}-${first + texts.length - 1}\n` + texts.map((text, index) => `${first + index}: ${text}`).join('\n') }, ...extra }] },
  ];
}
function selected(file, first, texts, snapshot = 'snapshot-1') {
  const text = texts.join('\n') + '\n';
  const rendered = `source ${file}:${first}-${first + texts.length - 1}\n${text}`;
  return { snapshot, packet: `CAMI selected source ${snapshot}\n${rendered}`, sources: [{ path: file, first, last: first + texts.length - 1, text, rendered }] };
}
function withLineEnding(packet, ending) {
  return { ...packet, packet: packet.packet.replaceAll('\n', ending), sources: packet.sources.map(source => ({ ...source,
    text: source.text.replaceAll('\n', ending), rendered: source.rendered.replaceAll('\n', ending) })) };
}
function result(messages, id) {
  return messages.flatMap(message => Array.isArray(message.content) ? message.content : []).find(part => part.type === 'tool-result' && part.id === id);
}

test('duplicates preserve IDs, tool catalogs fields, input, and the complete first origin', async () => {
  const messages = [...read('first', 'src/a.py', 1, [line(1), line(2)]), ...read('second', 'src/a.py', 1, [line(1), line(2)])];
  const before = structuredClone(messages);
  const projected = await projectContext(messages, options);
  assert.deepEqual(messages, before);
  assert.equal(result(projected.messages, 'first').result.value, result(messages, 'first').result.value);
  const compressed = result(projected.messages, 'second');
  assert.match(compressed.result.value, /CAMI repeated src\/a.py:1-2/u);
  assert.equal(compressed.id, 'second');
  assert.equal(compressed.name, 'read');
  assert.equal(compressed.private, 'result-field');
  assert.deepEqual(projected.messages[2], messages[2]);
  assert.equal(projected.audit.reusedLines, 2);
  assert.equal(projected.audit.removals.length, 1);
  assert.doesNotMatch(JSON.stringify(projected.audit), /def selected/u);
});

test('partial overlap retains raw numbering and changed source/path/coordinates', async () => {
  const messages = [...read('one', 'src/a.py', 2, [line(2), line(3)]), ...read('two', 'src/a.py', 1, [line(1), line(2), line(3), line(4)]), ...read('changed', 'src/a.py', 2, [line(2) + 'changed']), ...read('path', 'src/b.py', 2, [line(2)]), ...read('moved', 'src/a.py', 20, [line(2)])];
  const projected = await projectContext(messages, options);
  const overlap = result(projected.messages, 'two').result.value;
  assert.match(overlap, /\n1: def selected_1/u);
  assert.match(overlap, /CAMI repeated src\/a.py:2-3/u);
  assert.match(overlap, /\n4: def selected_4/u);
  for (const id of ['changed', 'path', 'moved']) assert.deepEqual(result(projected.messages, id), result(messages, id));
});

test('duplicate paths in one packet keep competing versions separate from witnesses on adjacent lines', async () => {
  const file = 'src/a:1,["é"].py';
  const original = [line(1), line(2), line(3)];
  const sources = [
    selected(file, 1, original).sources[0],
    selected(file, 2, [line(2) + ' changed']).sources[0],
  ];
  const initial = { snapshot: 'A', sources, packet: sources.map(source => source.rendered).join('') };
  const messages = [...read('other', 'a.py', 1, original), ...read('same', '/workspace/' + file, 1, original)];
  const projected = await projectContext(messages, { ...options, initial, current: selected(file, 1, original, 'B') });
  assert.equal(projected.audit.sourceUpdate, 'delta');
  assert.ok(projected.messages.at(-1).content[0].text.includes(`source ${file}:2-2\n${line(2)}\n`));
  assert.deepEqual(result(projected.messages, 'other'), result(messages, 'other'));
  assert.equal(result(projected.messages, 'same').result.value.split('\n')[2], `2: ${line(2)}`);
  assert.deepEqual(projected.audit.removals.map(r => r.intervals.map(i => [i.first, i.last])), [[[1, 1], [3, 3]]]);
  assert.equal(projected.audit.reusedLines, 4);
});

test('a shared result object cannot witness its own removal even with another version at that coordinate', async () => {
  const [call, answer] = read('same', 'a.py', 1, [line(1)]);
  const messages = [call, answer, answer, ...read('changed', 'a.py', 1, [line(1) + ' changed'])];
  const projected = await projectContext(messages, options);
  assert.equal(projected.messages, messages);
  assert.equal(projected.audit.status, 'invalid-final-origin');
  assert.deepEqual(projected.audit.removals, []);
});

test('native numbering must match every physical line exactly, including the separator', async () => {
  for (const prefix of ['01: ', '2: ', '1:', '1:\t', ' 1: ']) {
    const malformed = read('malformed', 'a.py', 1, [line(1)]);
    const part = result(malformed, 'malformed');
    part.result.value = part.result.value.replace('\n1: ', '\n' + prefix);
    const messages = [...read('first', 'a.py', 1, [line(1)]), ...malformed, ...read('last', 'a.py', 1, [line(1)])];
    const projected = await projectContext(messages, options);
    assert.deepEqual(projected.messages, messages);
    assert.deepEqual(projected.audit.uncertainPaths, ['a.py']);
    assert.equal(projected.audit.origins.length, 2);
  }
});

test('without a counter all native copies stay visible and audited, including empty lines', async () => {
  const lines = ['', line(1) + '\0\u2028\u2029', ''];
  const messages = [...read('first', '__proto__', 4, lines), ...read('second', '__proto__', 4, lines)];
  const projected = await projectContext(messages, { workspace });
  assert.deepEqual(projected.messages, messages);
  assert.deepEqual(projected.audit.removals, []);
  assert.equal(projected.audit.emittedLines, 6);
  assert.deepEqual(projected.audit.origins.map(o => [o.path, o.first, o.last, o.witness]), [
    ['__proto__', 4, 6, true], ['__proto__', 4, 6, true],
  ]);
  assert.equal(projected.audit.beforeBytes, projected.audit.afterBytes);
});

test('A to B to A reads retain raw source when the coordinate has multiple versions', async () => {
  const messages = [...read('first-a', 'a.py', 1, [line(1)]), ...read('b', 'a.py', 1, [line(1) + ' changed']), ...read('last-a', 'a.py', 1, [line(1)])];
  const projected = await projectContext(messages, options);
  assert.deepEqual(projected.messages, messages);
  assert.equal(projected.audit.removals.length, 0);
  assert.equal(projected.audit.reusedLines, 0);
});

test('multiple source versions still permit profitable omission of unchanged coordinates', async () => {
  const messages = [...read('first-a', 'a.py', 1, [line(1), line(2)]), ...read('b', 'a.py', 1, [line(1) + ' changed', line(2)]), ...read('last-a', 'a.py', 1, [line(1), line(2)])];
  const projected = await projectContext(messages, options);
  assert.deepEqual(result(projected.messages, 'first-a'), result(messages, 'first-a'));
  for (const id of ['b', 'last-a']) {
    const value = result(projected.messages, id).result.value;
    assert.equal(value.split('\n')[1], result(messages, id).result.value.split('\n')[1]);
    assert.match(value, /CAMI repeated a\.py:2-2/u);
    assert.ok(Buffer.byteLength(value) < Buffer.byteLength(result(messages, id).result.value));
  }
  assert.equal(projected.audit.reusedLines, 2);
  assert.deepEqual(projected.audit.removals.map(removal => removal.intervals.map(({ first, last }) => [first, last])), [[[2, 2]], [[2, 2]]]);
});

test('compaction removing an anchor restores source from same-process projected part', async () => {
  const messages = [...read('one', 'a.py', 1, [line(1)]), ...read('two', 'a.py', 1, [line(1)])];
  const first = await projectContext(messages, options);
  const compacted = first.messages.slice(2);
  const next = await projectContext(compacted, options);
  assert.equal(result(next.messages, 'two').result.value, result(messages, 'two').result.value);
  assert.equal(next.audit.removals.length, 0);
});

test('serialized references never establish coverage or get silently restored', async () => {
  const first = await projectContext([...read('one', 'a.py', 1, [line(1)]), ...read('two', 'a.py', 1, [line(1)])], options);
  const serialized = structuredClone(first.messages.slice(2));
  const messages = [...serialized, ...read('three', 'a.py', 1, [line(1)])];
  const next = await projectContext(messages, options);
  assert.deepEqual(result(next.messages, 'two'), result(messages, 'two'));
  assert.deepEqual(result(next.messages, 'three'), result(messages, 'three'));
  assert.equal(next.audit.unknownReferences, 1);
});

test('unknown, error, nontext, truncated and unpaired source formats stay unchanged', async () => {
  const anchor = read('anchor', 'a.py', 1, [line(1)]);
  const cases = [
    read('error', 'a.py', 1, [line(1)], { isError: true }),
    read('truncated', 'a.py', 1, [line(1)], { truncated: true }),
    read('object', 'a.py', 1, [line(1)]),
    read('wrong-name', 'a.py', 1, [line(1)]),
    read('suffix', 'a.py', 1, [line(1)]),
  ];
  cases[2][1].content[0].result = { type: 'json', value: { source: line(1) } };
  cases[3][1].content[0].name = 'shell';
  cases[4][1].content[0].result.value += '\n[truncated]';
  const unpaired = read('unpaired', 'a.py', 1, [line(1)])[1];
  const messages = [...anchor, ...cases.flat(), unpaired];
  const projected = await projectContext(messages, options);
  assert.deepEqual(projected.messages, messages);
});

test('user and shell source-like text do not establish origins', async () => {
  const native = read('read', 'a.py', 1, [line(1)]);
  const fake = native[1].content[0].result.value;
  const shell = read('shell', 'a.py', 1, [line(1)]);
  shell[0].content[0].name = shell[1].content[0].name = 'shell';
  const messages = [{ role: 'user', content: [{ type: 'text', text: fake }] }, ...shell, ...native];
  assert.deepEqual((await projectContext(messages, options)).messages, messages);
});

test('canonical paths reject traversal, dot segments, and backslash aliases', async () => {
  const anchor = read('first', 'src/a.py', 1, [line(1)]);
  for (const file of ['src/../src/a.py', './src/a.py', 'src\\a.py', '/outside/src/a.py']) {
    const messages = [...anchor, ...read('second', file, 1, [line(1)]), ...read('third', file, 1, [line(1)])];
    assert.deepEqual((await projectContext(messages, options)).messages, messages);
  }
  const absolute = [...anchor, ...read('absolute', '/workspace/src/a.py', 1, [line(1)])];
  assert.match(result((await projectContext(absolute, options)).messages, 'absolute').result.value, /CAMI repeated/u);
});

test('Unicode preserves displayed text; CRLF formats conservatively pass through', async () => {
  const unicode = `def café(): return '${'你好🙂'.repeat(40)}'`;
  const messages = [...read('first', 'café.py', 1, [unicode]), ...read('second', 'café.py', 1, [unicode])];
  assert.match(result((await projectContext(messages, options)).messages, 'second').result.value, /CAMI repeated/u);
  const crlf = structuredClone(messages);
  for (const message of crlf) for (const part of message.content) if (part.type === 'tool-result') part.result.value = part.result.value.replaceAll('\n', '\r\n');
  assert.deepEqual((await projectContext(crlf, options)).messages, crlf);
});

test('tiny lines and token-negative changes retain complete source', async () => {
  const small = [...read('first', 'a.py', 1, ['x']), ...read('second', 'a.py', 1, ['x'])];
  assert.deepEqual((await projectContext(small, options)).messages, small);
  const large = [...read('first', 'a.py', 1, [line(1)]), ...read('second', 'a.py', 1, [line(1)])];
  const unprofitable = async pairs => pairs.map(() => ({ before: 1, after: 2 }));
  assert.deepEqual((await projectContext(large, { workspace, countPairs: unprofitable })).messages, large);
});

test('initial full packet is inserted before unchanged task and supplies an actual witness', async () => {
  const initial = selected('a.py', 1, [line(1)]);
  const task = { role: 'user', content: [{ type: 'text', text: 'Please fix the bug' }] };
  const messages = [task, ...read('read', 'a.py', 1, [line(1)])];
  const projected = await projectContext(messages, { ...options, initial });
  assert.equal(projected.messages[0].content[0].text, initial.packet);
  assert.equal(projected.messages[1], task);
  assert.match(result(projected.messages, 'read').result.value, /CAMI repeated/u);
  const again = await projectContext(projected.messages, { ...options, initial });
  assert.equal(again.messages.filter(message => message.content?.[0]?.text === initial.packet).length, 1);
  const compacted = projected.messages.slice(1);
  const restored = await projectContext(compacted, { ...options, initial });
  assert.equal(restored.messages[0].content[0].text, initial.packet);
});

test('current delta appends changed source, preserves baseline and fits envelope budget', async () => {
  const lines = Array.from({ length: 8 }, (_, index) => line(index + 1));
  const initial = selected('a.py', 1, lines, 'old');
  const changed = [...lines]; changed[3] += ' # current edit';
  const current = selected('a.py', 1, changed, 'new');
  const task = { role: 'user', content: [{ type: 'text', text: 'task' }] };
  const projected = await projectContext([task], { ...options, initial, current, budget: 1800 });
  assert.equal(projected.messages[0].content[0].text, initial.packet);
  assert.equal(projected.messages[1], task);
  const delta = projected.messages.at(-1).content[0].text;
  assert.match(delta, /current source snapshot new/u);
  assert.match(delta, /source a.py:4-4/u);
  assert.match(delta, /current edit/u);
  assert.match(delta, /7 selected lines unchanged/u);
  assert.equal(projected.audit.sourceUpdate, 'delta');
});

test('current unchanged receipts require actual retained full source; full fallback is exact', async () => {
  const initial = selected('a.py', 1, Array.from({ length: 8 }, (_, i) => line(i)), 'old');
  const current = { ...initial, snapshot: 'new' };
  const projected = await projectContext([], { ...options, initial, current, budget: 1800 });
  assert.equal(projected.audit.sourceUpdate, 'unchanged');
  assert.match(projected.messages.at(-1).content[0].text, /8 selected lines unchanged/u);
  const withoutAnchor = await projectContext([], { ...options, current, budget: 1800 });
  assert.equal(withoutAnchor.audit.sourceUpdate, 'full-fallback');
  assert.equal(withoutAnchor.messages.at(-1).content[0].text, current.packet);
  const tinyBudget = await projectContext([], { ...options, initial, current, budget: 1 });
  assert.equal(tinyBudget.audit.sourceUpdate, 'full-fallback');
});

test('malformed metadata is conservative and tokenizer operational failures propagate', async () => {
  const messages = read('first', 'a.py', 1, [line(1)]);
  const initial = selected('a.py', 1, [line(1)]);
  initial.sources[0].last = 9;
  const bad = await projectContext(messages, { ...options, initial });
  assert.equal(bad.messages, messages);
  assert.equal(bad.audit.status, 'invalid-input');
  await assert.rejects(projectContext([...messages, ...read('second', 'a.py', 1, [line(1)])], { workspace, countPairs: async () => { throw new Error('tokenizer unavailable'); } }), /tokenizer unavailable/u);
});

test('trusted CRLF and CR-only packets remain complete but cannot authorize omission', async () => {
  for (const ending of ['\r\n', '\r']) {
    const initial = selected('a.py', 1, [line(1), line(2)]);
    initial.packet = initial.packet.replaceAll('\n', ending);
    initial.sources[0].text = initial.sources[0].text.replaceAll('\n', ending);
    initial.sources[0].rendered = initial.sources[0].rendered.replaceAll('\n', ending);
    const messages = read('read', 'a.py', 1, [line(1), line(2)]);
    const projected = await projectContext(messages, { ...options, initial, current: initial });
    assert.equal(projected.messages[0].content[0].text, initial.packet);
    assert.equal(projected.messages.filter(message => message.content?.some(part => part.text === initial.packet)).length, 1);
    assert.deepEqual(result(projected.messages, 'read'), result(messages, 'read'));
    assert.equal(projected.audit.sourceUpdate, 'already-current');
  }
});

test('changed candidate maps with no source always append their actual full packet', async () => {
  const initial = { packet: 'CAMI map old\na.py:old_name:1-4\n', snapshot: 'old', sources: [] };
  const current = { packet: 'CAMI map new\na.py:new_name:10-14\n', snapshot: 'new', sources: [] };
  const projected = await projectContext([], { ...options, initial, current });
  assert.equal(projected.messages[0].content[0].text, initial.packet);
  assert.equal(projected.messages.at(-1).content[0].text, current.packet);
  assert.equal(projected.audit.sourceUpdate, 'full-fallback');
  assert.equal(projected.audit.origins.length, 0);
});

test('Unicode line separators inside source are not physical line boundaries', async () => {
  const text = `const x = '${'literal\u2028content'.repeat(20)}'`;
  const initial = selected('a.py', 1, [text]);
  const messages = read('read', 'a.py', 1, [text]);
  const projected = await projectContext(messages, { ...options, initial });
  // The pinned Read grammar uses dot without dotAll, so this unusual native read
  // remains conservative even though the trusted packet is valid and inserted.
  assert.equal(projected.messages[0].content[0].text, initial.packet);
  assert.equal(projected.audit.status, 'projected');
});

test('malformed neutral content conservatively passes through', async () => {
  const messages = [{ role: 'tool', content: [null] }];
  const projected = await projectContext(messages, options);
  assert.equal(projected.messages, messages);
  assert.equal(projected.audit.status, 'invalid-input');
});

test('mutated projected parts do not restore stale cached source or IDs', async () => {
  const first = await projectContext([...read('one', 'a.py', 1, [line(1)]), ...read('two', 'a.py', 1, [line(1)])], options);
  const compacted = first.messages.slice(2);
  result(compacted, 'two').result.value += '\nexternally changed';
  const before = structuredClone(compacted);
  const projected = await projectContext(compacted, options);
  assert.deepEqual(projected.messages, before);
  assert.equal(projected.audit.unknownReferences, 1);
});

test('unknown text results with a nonstring value stay unchanged', async () => {
  const messages = read('unknown', 'a.py', 1, [line(1)]);
  messages[1].content[0].result.value = 7;
  assert.deepEqual((await projectContext(messages, options)).messages, messages);
});

test('an identical current packet is present once, even when shorter than a receipt', async () => {
  const initial = selected('a.py', 1, ['x = 1'], 'a'.repeat(64));
  let tokenizerCalls = 0;
  const config = { workspace, initial, current: initial,
    countPairs: async pairs => { tokenizerCalls++; return countPairs(pairs); } };
  const projected = await projectContext([], config);
  assert.equal(projected.messages.length, 2);
  assert.equal(projected.messages[0].content[0].text, initial.packet);
  assert.equal(projected.messages.at(-1).content[0].text, `CAMI current source snapshot ${'a'.repeat(12)}\n`);
  assert.equal(projected.audit.snapshot, initial.snapshot);
  assert.equal(projected.audit.sourceUpdate, 'already-current');
  const again = await projectContext(projected.messages, config);
  assert.deepEqual(again.messages, projected.messages);
  assert.equal(again.messages.filter(message => message.content?.[0]?.text === initial.packet).length, 1);
  assert.equal(tokenizerCalls, 0);
});

test('a snapshot stamp equal to the trusted packet remains an audited origin', async () => {
  const packet = 'CAMI current source snapshot A\n';
  const initial = { snapshot: 'A', packet, sources: [{ path: 'a.py', first: 1, last: 1, text: packet, rendered: packet }] };
  const task = { role: 'user', content: [{ type: 'text', text: 'task' }] };
  const projected = await projectContext([task], { ...options, initial, current: initial });
  assert.equal(projected.audit.sourceUpdate, 'already-current');
  assert.deepEqual(projected.audit.origins.map(o => o.message), [0, 2]);
});

test('current updates retransmit changed coordinates for both A to B and external ABA histories', async () => {
  const a = Array.from({ length: 8 }, (_, index) => line(index + 1));
  const b = [...a]; b[3] += ' # version B';
  const initial = selected('a.py', 1, a, 'A');
  const messages = read('retained-b', 'a.py', 1, b);
  for (const current of [selected('a.py', 1, b, 'B'), initial]) {
    const projected = await projectContext(messages, { ...options, initial, current });
    const delta = projected.messages.at(-1).content[0].text;
    assert.equal(projected.audit.sourceUpdate, 'delta');
    assert.ok(delta.includes(`source a.py:4-4\n${current.sources[0].text.split('\n')[3]}\n`));
    assert.match(delta, /7 selected lines unchanged/u);
    assert.doesNotMatch(delta, /8 selected lines unchanged/u);
    assert.match(result(projected.messages, 'retained-b').result.value, /\n4: .*version B/u);
    assert.ok(Buffer.byteLength(delta) < Buffer.byteLength(current.packet));
  }
});

test('tiny ambiguous current packets use full source instead of unchanged receipts or skips', async () => {
  const initial = selected('a.py', 1, ['x = 1'], 'A');
  const messages = read('retained-b', 'a.py', 1, ['x = 2']);
  for (const current of [selected('a.py', 1, ['x = 2'], 'B'), initial]) {
    const projected = await projectContext(messages, { ...options, initial, current });
    assert.equal(projected.audit.sourceUpdate, 'full-fallback');
    assert.equal(projected.messages.at(-1).content[0].text, current.packet);
    assert.deepEqual(result(projected.messages, 'retained-b'), result(messages, 'retained-b'));
  }
});

test('trusted CRLF and CR packets contribute conflicts to native omissions and current receipts', async () => {
  const a = Array.from({ length: 8 }, (_, index) => line(index + 1));
  const b = [...a]; b[3] += ' # version B';
  for (const ending of ['\r\n', '\r']) {
    const initial = withLineEnding(selected('a.py', 1, a, 'A'), ending);
    const current = selected('a.py', 1, b, 'B');
    const messages = [...read('b-one', 'a.py', 1, b), ...read('b-two', 'a.py', 1, b)];
    const projected = await projectContext(messages, { ...options, initial, current });
    const delta = projected.messages.at(-1).content[0].text;
    assert.equal(projected.messages[0].content[0].text, initial.packet);
    assert.match(delta, /source a\.py:4-4/u);
    assert.match(delta, /version B/u);
    assert.match(delta, /7 selected lines unchanged/u);
    assert.equal(projected.audit.sourceUpdate, 'delta');
    for (const id of ['b-one', 'b-two']) assert.match(result(projected.messages, id).result.value, /\n4: .*version B/u);
  }
});

test('competing native CRLF reads prevent already-current skips but never authorize omissions', async () => {
  const a = Array.from({ length: 8 }, (_, index) => line(index + 1));
  const b = [...a]; b[3] += ' # CRLF version B';
  const initial = selected('a.py', 1, a, 'A');
  const crlf = read('crlf-b', 'a.py', 1, b);
  crlf[1].content[0].result.value = crlf[1].content[0].result.value.replaceAll('\n', '\r\n');
  const messages = [...crlf, ...read('a-again', 'a.py', 1, a)];
  const projected = await projectContext(messages, { ...options, initial, current: initial });
  const delta = projected.messages.at(-1).content[0].text;
  assert.equal(projected.audit.sourceUpdate, 'delta');
  assert.ok(delta.includes(`source a.py:4-4\n${a[3]}\n`));
  assert.match(delta, /7 selected lines unchanged/u);
  assert.deepEqual(result(projected.messages, 'crlf-b'), result(messages, 'crlf-b'));
  assert.equal(result(projected.messages, 'a-again').result.value.split('\n')[1], '[CAMI repeated a.py:1-3; full source retained above]');
  assert.ok(result(projected.messages, 'a-again').result.value.includes(`\n4: ${a[3]}\n`));
  const withoutWitness = [...crlf, ...read('b-again', 'a.py', 1, b)];
  const unchanged = await projectContext(withoutWitness, options);
  assert.deepEqual(unchanged.messages, withoutWitness);
  assert.equal(unchanged.audit.reusedLines, 0);
});

test('identical CRLF and CR current packets cannot skip a competing retained version', async () => {
  for (const ending of ['\r\n', '\r']) {
    const initial = withLineEnding(selected('a.py', 1, ['x = 1'], 'A'), ending);
    const messages = read('b', 'a.py', 1, ['x = 2']);
    const projected = await projectContext(messages, { ...options, initial, current: initial });
    assert.equal(projected.audit.sourceUpdate, 'full-fallback');
    assert.equal(projected.messages.at(-1).content[0].text, initial.packet);
    assert.deepEqual(result(projected.messages, 'b'), result(messages, 'b'));
  }
});

test('task anchoring inserts immediately before the latest exact task without reordering history', async () => {
  const task = 'Fix the current task';
  const user = text => ({ role: 'user', content: [{ type: 'text', text }] });
  const assistant = text => ({ role: 'assistant', content: [{ type: 'text', text }] });
  const initial = selected('a.py', 1, ['x = 1']);
  const messages = [user('Earlier task'), assistant('Earlier answer'), user(task), assistant('Earlier attempt'), user(`${task} extra`), user(task), assistant('Current attempt')];
  const projected = await projectContext(messages, { ...options, initial, task });
  assert.deepEqual(projected.messages, [...messages.slice(0, 5), { role: 'user', content: [{ type: 'text', text: initial.packet }] }, ...messages.slice(5)]);
  const again = await projectContext(projected.messages, { ...options, initial, task });
  assert.deepEqual(again.messages, projected.messages);
});

test('a new task gets its packet at its own anchor even when identical source exists earlier', async () => {
  const initial = selected('a.py', 1, ['x = 1']);
  const oldTask = { role: 'user', content: [{ type: 'text', text: 'Old task' }] };
  const first = await projectContext([oldTask], { ...options, initial, task: 'Old task' });
  const nextTask = { role: 'user', content: [{ type: 'text', text: 'New task' }] };
  const messages = [...first.messages, nextTask];
  const next = await projectContext(messages, { ...options, initial, current: initial, task: 'New task' });
  assert.deepEqual(next.messages.slice(0, first.messages.length), first.messages);
  assert.equal(next.messages.at(-3).content[0].text, initial.packet);
  assert.equal(next.messages.at(-2), nextTask);
  assert.equal(next.messages.at(-1).content[0].text, 'CAMI current source snapshot snapshot-1\n');
  assert.equal(next.audit.sourceUpdate, 'already-current');
});

test('a compacted-away task appends its packet after history and remains idempotent', async () => {
  const initial = selected('a.py', 1, ['x = 1']);
  const task = 'Compacted task';
  const summary = { role: 'assistant', content: [{ type: 'text', text: 'Retained summary' }] };
  const first = await projectContext([{ role: 'user', content: [{ type: 'text', text: task }] }, summary], { ...options, initial, task });
  const compacted = [first.messages[0], summary];
  const projected = await projectContext(compacted, { ...options, initial, current: initial, task });
  assert.deepEqual(projected.messages.slice(0, compacted.length), compacted);
  assert.equal(projected.messages.at(-2).content[0].text, initial.packet);
  assert.equal(projected.messages.at(-1).content[0].text, 'CAMI current source snapshot snapshot-1\n');
  const again = await projectContext(projected.messages, { ...options, initial, current: initial, task });
  assert.deepEqual(again.messages, projected.messages);
});

test('Unicode separators inside a physical source line remain visible as one line', async () => {
  const text = line(1) + ' # one\u2028two';
  const messages = [...read('unicode-first', 'a.py', 1, [text]), ...read('unicode-second', 'a.py', 1, [text])];
  const projected = await projectContext(messages, options);
  assert.equal(result(projected.messages, 'unicode-first').result.value, result(messages, 'unicode-first').result.value);
  assert.match(result(projected.messages, 'unicode-second').result.value, /CAMI repeated a.py:1-1/u);
});

test('unrecognized reads cannot hide a competing version at a known path', async () => {
  const initial = selected('a.py', 1, [line(1), line(2)]);
  const unknown = read('unknown', 'a.py', 1, [line(1), line(2)]);
  unknown[1].content[0].result.value = 'Read file a.py, unsupported format\nCOMPETING_SOURCE';
  const latest = read('latest', 'a.py', 1, [line(1), line(2)]);
  const projected = await projectContext([...unknown, ...latest], { ...options, initial, current: initial });
  assert.equal(result(projected.messages, 'latest').result.value, result(latest, 'latest').result.value);
  assert.notEqual(projected.audit.sourceUpdate, 'already-current');
  assert.notEqual(projected.audit.sourceUpdate, 'unchanged');
  assert.deepEqual(projected.audit.uncertainPaths, ['a.py']);
});

test('later current-source changes do not rehydrate an earlier unambiguous native reference', async () => {
  const a = Array.from({ length: 8 }, (_, index) => line(index + 1));
  const b = [...a]; b[3] += ' # current B';
  const initial = selected('a.py', 1, a, 'A');
  const current = selected('a.py', 1, b, 'B');
  const messages = read('old-a', 'a.py', 1, a);
  const first = await projectContext(messages, { ...options, initial, current: initial });
  const reference = result(first.messages, 'old-a').result.value;
  assert.match(reference, /CAMI repeated a\.py:1-8/u);
  const projected = await projectContext(first.messages, { ...options, initial, current });
  assert.equal(result(projected.messages, 'old-a').result.value, reference);
  const delta = projected.messages.at(-1).content[0].text;
  assert.ok(delta.includes(`source a.py:4-4\n${b[3]}\n`));
  assert.match(delta, /7 selected lines unchanged/u);
  assert.equal(projected.audit.sourceUpdate, 'delta');
});

test('native references use preceding versions while current receipts use all retained history', async () => {
  const a = Array.from({ length: 8 }, (_, index) => line(index + 1));
  const b = [...a]; b[3] += ' # retained B';
  const initial = selected('a.py', 1, a, 'A');
  const current = selected('a.py', 1, b, 'B');
  const messages = [...read('early-a', 'a.py', 1, a), ...read('later-b', 'a.py', 1, b), ...read('latest-a', 'a.py', 1, a)];
  const projected = await projectContext(messages, { ...options, initial, current });
  assert.match(result(projected.messages, 'early-a').result.value, /CAMI repeated a\.py:1-8/u);
  assert.ok(result(projected.messages, 'latest-a').result.value.includes(`\n4: ${a[3]}\n`));
  const delta = projected.messages.at(-1).content[0].text;
  assert.ok(delta.includes(`source a.py:4-4\n${b[3]}\n`));
  assert.match(delta, /7 selected lines unchanged/u);
});

test('an identical current source stamps currentness after opaque model history without a tokenizer', async () => {
  const initial = selected('a.py', 1, ['x = 1'], 'current-A');
  const task = 'Fix this task';
  const messages = [{ role: 'user', content: [{ type: 'text', text: task }] }, { role: 'assistant', content: [{ type: 'text', text: 'Opaque retained reasoning about a previous version B' }] }];
  const config = { workspace, initial, current: initial, task,
    countPairs: async () => { throw new Error('unexpected tokenizer subprocess'); } };
  const projected = await projectContext(messages, config);
  assert.deepEqual(projected.messages.slice(1, -1), messages);
  assert.equal(projected.messages.at(-1).content[0].text, 'CAMI current source snapshot current-A\n');
  assert.equal(projected.messages.filter(message => message.content?.[0]?.text === initial.packet).length, 1);
  assert.deepEqual((await projectContext(projected.messages, config)).messages, projected.messages);
});

test('unsupported contained Read aliases block normalized paths without becoming witnesses', async () => {
  const initial = selected('a.py', 1, [line(1), line(2)]);
  for (const alias of ['./a.py', 'src/../a.py', '/workspace/src/../a.py', 'src//../a.py']) {
    const unsupported = read('unsupported', alias, 1, [line(1) + ' version B', line(2)]);
    const latest = read('latest', 'a.py', 1, [line(1), line(2)]);
    const messages = [...unsupported, ...latest];
    const projected = await projectContext(messages, { ...options, initial, current: initial });
    assert.deepEqual(result(projected.messages, 'unsupported'), result(messages, 'unsupported'));
    assert.deepEqual(result(projected.messages, 'latest'), result(messages, 'latest'));
    assert.deepEqual(projected.audit.uncertainPaths, ['a.py']);
    assert.notEqual(projected.audit.sourceUpdate, 'already-current');
    assert.notEqual(projected.audit.sourceUpdate, 'unchanged');
    assert.doesNotMatch(projected.messages.at(-1).content[0].text, /selected lines unchanged/u);
  }
});

test('unsupported aliases outside the workspace do not block unrelated contained source', async () => {
  const initial = selected('a.py', 1, [line(1)]);
  for (const alias of ['../a.py', '/outside/../a.py', 'src\\a.py']) {
    const unsupported = read('unsupported', alias, 1, [line(1) + ' outside version']);
    const latest = read('latest', 'a.py', 1, [line(1)]);
    const messages = [...unsupported, ...latest];
    const projected = await projectContext(messages, { ...options, initial });
    assert.deepEqual(result(projected.messages, 'unsupported'), result(messages, 'unsupported'));
    assert.deepEqual(projected.audit.uncertainPaths, []);
    assert.match(result(projected.messages, 'latest').result.value, /CAMI repeated a\.py:1-1/u);
  }
});
