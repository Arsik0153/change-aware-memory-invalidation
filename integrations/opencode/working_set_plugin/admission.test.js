import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { adaptersKnown } from './admission.js';
const own = { id: 'cami.working_set', state: { status: 'active' }, source: { type: 'local', path: fileURLToPath(new URL('.', import.meta.url)).replace(/\/$/, '') } };
const builtin = { id: 'opencode.config.permissions', state: { status: 'active' }, source: { type: 'builtin' } };
const check = list => adaptersKnown({ app: { version: '2.2.5' }, plugin: { list: async () => ({ location: {}, data: list }) } });
test('stock loader plus exact own local source is admitted', async () => { assert.equal(await check([builtin, own]), true); });
test('unknown external adapters and arbitrary matching IDs abstain before permission evaluation', async () => {
  for (const item of [
    { ...builtin, source: { type: 'sdk' } },
    { ...own, source: { type: 'local', path: '/tmp' } },
    { ...own, source: { type: 'package', target: 'pretend' } },
    { ...builtin, state: { status: 'failed' } },
  ]) assert.equal(await check([builtin, own, item]), false);
});
test('explicit audited closure pins a local adapter; mismatch/missing/inventory changes abstain', async () => {
  const { mkdtemp, writeFile, rm } = await import('node:fs/promises');
  const { tmpdir } = await import('node:os');
  const { createHash } = await import('node:crypto');
  const path = await import('node:path');
  const directory = await mkdtemp(path.join(tmpdir(), 'cami-adapter-'));
  try {
    const entry = path.join(directory, 'adapter.js'), manifest = path.join(directory, 'trust.json');
    const code = 'export default { id: "generic.audited_adapter" };\n';
    await writeFile(entry, code);
    const descriptor = { source: entry, entry, files: [{ path: entry, sha256: createHash('sha256').update(code).digest('hex') }], contract: 'identity-preserving-permissions/1', closure_complete: true, operator_attestation: 'Audited complete static closure with no permission hooks.' };
    await writeFile(manifest, JSON.stringify({ version: 1, adapters: [descriptor] }));
    const external = { id: 'generic.audited_adapter', source: { type: 'local', path: entry }, state: { status: 'active' } };
    const api = list => ({ app: { version: '2.2.5' }, plugin: { list: async () => ({ location: {}, data: list }) } });
    assert.equal(await adaptersKnown(api([builtin, own, external]), manifest), true);
    assert.equal(await adaptersKnown(api([builtin, own]), manifest), false);
    assert.equal(await adaptersKnown(api([builtin, own, external, { ...external, source: { type: 'sdk' } }]), manifest), false);
    await writeFile(entry, code + '// changed\n');
    assert.equal(await adaptersKnown(api([builtin, own, external]), manifest), false);
    await rm(entry);
    assert.equal(await adaptersKnown(api([builtin, own, external]), manifest), false);
  } finally { await rm(directory, { recursive: true, force: true }); }
});
