import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import plugin from './plugin.js';

test('nonserializable protected context fails open before inventory or permission probes', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), 'cami-plugin-'));
  const keys = ['CAMI_RETENTION_BINARY', 'CAMI_RETENTION_ROOT', 'CAMI_RETENTION_ARCHIVE', 'CAMI_RETENTION_AUDIT'];
  const previous = keys.map(key => process.env[key]);
  let callback, probes = 0, dispose;
  try {
    process.env.CAMI_RETENTION_BINARY = '/unused';
    process.env.CAMI_RETENTION_ROOT = directory;
    process.env.CAMI_RETENTION_ARCHIVE = directory;
    process.env.CAMI_RETENTION_AUDIT = path.join(directory, 'audit.jsonl');
    dispose = await plugin.setup({
      event: { subscribe: async () => ({ async *[Symbol.asyncIterator]() {} }) },
      session: { hook: async (_, hook) => { callback = hook; } },
      plugin: { list: async () => { probes++; throw Error('unreachable'); } },
      permission: { assert: async () => { probes++; throw Error('unreachable'); } },
    });
    const cyclic = {}; cyclic.self = cyclic;
    for (const attachment of [1n, cyclic]) {
      const messages = [{ role: 'user', attachment }];
      const event = { sessionID: 'ses_owned', messages };
      await callback(event);
      assert.equal(event.messages, messages);
      assert.equal(event.messages[0].attachment, attachment);
    }
    assert.equal(probes, 0);
    const rows = (await readFile(process.env.CAMI_RETENTION_AUDIT, 'utf8')).trim().split('\n').map(JSON.parse);
    assert.equal(rows.length, 2);
    assert.ok(rows.every(row => row.status === 'failed-open'));
  } finally {
    dispose?.();
    keys.forEach((key, index) => { if (previous[index] === undefined) delete process.env[key]; else process.env[key] = previous[index]; });
    await rm(directory, { recursive: true, force: true });
  }
});
