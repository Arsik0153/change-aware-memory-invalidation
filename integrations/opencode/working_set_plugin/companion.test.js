import assert from 'node:assert/strict';
import { mkdtemp, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import plugin from './plugin.js';

// Exercise the real child pipes and context hook without OpenCode or a provider.
const fixture = String.raw`#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path

close_input = Path(sys.argv[sys.argv.index('--history-root') + 1]) / 'close-input'
if close_input.exists():
    close_input.unlink()
    os.close(0)
    time.sleep(.25)
    sys.exit()

for line in sys.stdin.buffer:
    request = json.loads(line)
    mode = request['session_id']
    if mode == 'drop_utf8':
        os.write(1, b'{"value":"\xf0')
        sys.exit(2)
    if mode == 'drop':
        os.write(1, b'{"id":')
        sys.exit(2)
    messages = request['messages']
    audit = {'status': 'no-op', 'echo': messages[0]['content'][-3:], 'pid': os.getpid(), 'mode': mode}
    # Keep replies small when testing the request limit independently.
    if mode.startswith('request_'):
        messages = []
    result = {'messages': None if mode == 'invalid' else messages, 'audit': audit}
    data = json.dumps({'id': -1 if mode == 'wrong' else request['id'], 'result': result},
                      ensure_ascii=False).encode()
    if mode in ('limit', 'over'):
        data = data.ljust(8 * 1024 * 1024 - 1 if mode == 'limit' else 8 * 1024 * 1024)
    if mode == 'malformed':
        data = data.replace('Δ'.encode(), b'\xff', 1)
    if mode == 'extra':
        # A second frame in the same write must not become the next request's reply.
        extra = json.dumps({'id': request['id'] + 1, 'result': result}).encode()
        os.write(1, data + b'\n' + extra + b'\n')
        continue
    if mode == 'split':
        # Split two-, three- and four-byte characters, then deliver LF separately.
        suffix = 'Δ€😀'.encode()
        split = data.rindex(suffix)
        for i in range(0, split, 16384):
            sys.stdout.buffer.write(data[i:min(i+16384, split)])
            sys.stdout.buffer.flush()
            time.sleep(.002)
        for byte in suffix:
            os.write(1, bytes([byte]))
            time.sleep(.002)
        sys.stdout.buffer.write(data[split + len(suffix):])
        sys.stdout.buffer.flush()
        time.sleep(.01)
        data = b''
    sys.stdout.buffer.write(data + b'\n')
    sys.stdout.buffer.flush()
    if mode == 'exit':
        sys.exit()
`;

async function withCompanion(run) {
  const root = await realpath(await mkdtemp(path.join(tmpdir(), 'cami-pipe-')));
  const binary = path.join(root, 'companion'), audit = path.join(root, 'audit.jsonl');
  const env = { CAMI_RETENTION_BINARY: binary, CAMI_RETENTION_ROOT: root, CAMI_RETENTION_ARCHIVE: root,
    CAMI_RETENTION_AUDIT: audit, CAMI_RETENTION_TOOL_PREFIX: 'test_', CAMI_RETENTION_TRUST_MANIFEST: '' };
  const previous = Object.keys(env).map(key => [key, process.env[key]]);
  let hook, dispose;
  try {
    await writeFile(binary, fixture, { mode: 0o700 });
    Object.assign(process.env, env);
    const own = await realpath(fileURLToPath(new URL('.', import.meta.url)));
    dispose = await plugin.setup({
      app: { version: '2.2.5' },
      event: { subscribe: async () => ({ async *[Symbol.asyncIterator]() {} }) },
      plugin: { list: async () => ({ data: [{ id: plugin.id, state: { status: 'active' }, source: { type: 'local', path: own } }] }) },
      session: { get: async () => ({ location: { directory: root } }), context: async () => [],
        hook: async (_, callback) => { hook = callback; } },
    });
    async function call(sessionID, expected = 'no-op', content = 'Δ€😀') {
      const messages = [{ role: 'user', content }];
      const event = { sessionID, tools: { test_code_history: {} }, messages };
      await hook(event);
      assert.equal(event.messages, messages);
      assert.equal(event.messages[0].content, content);
      const rows = (await readFile(audit, 'utf8')).trim().split('\n').map(JSON.parse);
      const row = rows.findLast(value => value.session_id === sessionID);
      assert.equal(row?.status, expected, sessionID);
      if (expected === 'failed-open') assert.equal(row.stage, 'prepare');
      else {
        assert.equal(row.mode, sessionID);
        assert.equal(row.echo, 'Δ€😀');
      }
      return row.pid;
    }
    await run(call, root);
  } finally {
    dispose?.();
    for (const [key, value] of previous) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
    await rm(root, { recursive: true, force: true });
  }
}

test('serialized requests preserve split UTF-8 and drain a final response at exit', () => withCompanion(async call => {
  const [first, second] = await Promise.all([call('split', 'no-op', 'x'.repeat(1024 * 1024) + 'Δ€😀'), call('other')]);
  assert.equal(first, second);
  assert.equal(await call('exit'), first);
}));

test('partial, extra or invalid replies cannot poison the next request', () => withCompanion(async call => {
  for (const mode of ['drop', 'drop_utf8', 'malformed', 'extra', 'wrong', 'invalid']) {
    await call(mode, 'failed-open');
    await call('after_' + mode);
  }
}));

test('the 8 MiB response limit counts UTF-8 bytes and the final LF', () => withCompanion(async call => {
  await call('limit');
  await call('over', 'failed-open');
  await call('after_over');
}));

test('large requests near the 8 MiB limit use the exact UTF-8 byte count', () => withCompanion(async call => {
  const triples = Math.floor(8 * 1024 * 1024 / 3);
  // The conservative bound exceeds the limit, but the mixed-width message fits.
  await call('request_fits', 'no-op', '€'.repeat(triples - 100) + 'x'.repeat(100) + 'Δ€😀');
  await call('request_bmp', 'failed-open', '€'.repeat(triples));
  await call('request_astral', 'failed-open', '😀'.repeat(2 * 1024 * 1024));
  await call('recover');
}));

test('a broken stdin fails open once and leaves the host alive for a fresh child', () => withCompanion(async (call, root) => {
  await writeFile(path.join(root, 'close-input'), '');
  await call('broken', 'failed-open', 'x'.repeat(2 * 1024 * 1024));
  await call('recover');
}));
