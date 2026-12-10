import { realpath, lstat, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
const ownDirectory = path.dirname(fileURLToPath(import.meta.url));
const CONTRACT = 'identity-preserving-permissions/1';
async function canonical(value, file) {
  if (typeof value !== 'string' || !path.isAbsolute(value) || await realpath(value) !== value) throw Error('noncanonical trust path');
  const stat = await lstat(value);
  if (stat.isSymbolicLink() || file && (!stat.isFile() || stat.size > 1024 * 1024)) throw Error('unsupported trust file');
  return stat;
}
async function trusted(manifestPath) {
  if (!manifestPath) return new Set();
  const stat = await canonical(manifestPath, true);
  if (stat.size > 256 * 1024) throw Error('trust manifest limit');
  const manifest = JSON.parse(await readFile(manifestPath, 'utf8'));
  if (manifest.version !== 1 || !Array.isArray(manifest.adapters) || manifest.adapters.length > 32) throw Error('trust manifest format');
  const sources = new Set(); let total = 0, count = 0;
  for (const adapter of manifest.adapters) {
    if (adapter.contract !== CONTRACT || adapter.closure_complete !== true
        || typeof adapter.operator_attestation !== 'string' || !adapter.operator_attestation.trim()
        || !Array.isArray(adapter.files) || !adapter.files.length || sources.has(adapter.source)) throw Error('unattested adapter');
    const source = await canonical(adapter.source, false);
    await canonical(adapter.entry, true);
    if (source.isFile() ? adapter.source !== adapter.entry : !source.isDirectory() || !adapter.entry.startsWith(adapter.source + path.sep)) throw Error('adapter entry identity');
    const files = new Set();
    for (const file of adapter.files) {
      const info = await canonical(file.path, true);
      if (!/^[a-f0-9]{64}$/.test(file.sha256) || files.has(file.path)) throw Error('trust file format');
      total += info.size; count++;
      if (total > 8 * 1024 * 1024 || count > 128) throw Error('trust closure limit');
      const bytes = await readFile(file.path);
      if (bytes.length !== info.size || createHash('sha256').update(bytes).digest('hex') !== file.sha256) throw Error('trust content changed');
      files.add(file.path);
    }
    if (!files.has(adapter.entry)) throw Error('entry not pinned');
    if (source.isDirectory()) {
      const packagePath = path.join(adapter.source, 'package.json');
      if (!files.has(packagePath)) throw Error('package entry mapping not pinned');
      const pkg = JSON.parse(await readFile(packagePath, 'utf8'));
      if (typeof pkg.exports !== 'string' || !pkg.exports.startsWith('./')
          || path.resolve(adapter.source, pkg.exports) !== adapter.entry) throw Error('unsupported package mapping');
    }
    sources.add(adapter.source);
  }
  return sources;
}
// Source identity is supplied by the supported loader; arbitrary IDs are insufficient.
export async function adaptersKnown(api, manifestPath) {
  try {
    if (api.app?.version !== '2.2.5') return false;
    const inventory = (await api.plugin.list())?.data;
    if (!Array.isArray(inventory) || !inventory.length || inventory.length > 256) return false;
    const own = await realpath(ownDirectory);
    const pinned = await trusted(manifestPath);
    let foundOwn = false;
    for (const item of inventory) {
      if (item?.state?.status !== 'active') return false;
      if (item.source?.type === 'builtin') continue;
      if (item.source?.type !== 'local' || typeof item.source.path !== 'string') return false;
      const source = await realpath(item.source.path);
      if (source !== item.source.path) return false;
      if (item.id === 'cami.working_set' && (source === own || source === path.join(own, 'plugin.js'))) {
        if (foundOwn) return false;
        foundOwn = true; continue;
      }
      if (!pinned.delete(source)) return false;
    }
    // Inventory additions/removals and stale manifest entries abstain.
    return foundOwn && pinned.size === 0;
  } catch { return false; }
}
