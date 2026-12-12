import { createHash } from 'node:crypto';
import { constants } from 'node:fs';
import { open, opendir, realpath, lstat } from 'node:fs/promises';
import { dirname, isAbsolute, join, relative, sep } from 'node:path';

const digest = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const identifier = value => typeof value === 'string' && /^[\w@./-]{1,256}$/.test(value);
const inside = (parent, file) => {
  const name = relative(parent, file);
  return name !== '..' && !name.startsWith('..' + sep) && !isAbsolute(name);
};
const json = bytes => JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));

async function canonical(path, root) {
  if (typeof path !== 'string' || path.length > 4096 || !isAbsolute(path)
      || /[\p{C}\uFFFD]/u.test(path) || inside(root, path) || await realpath(path) !== path)
    throw Error('unsafe trust path');
  return lstat(path);
}

async function checkedFile(path, hash, root, budget) {
  if (!digest(hash)) throw Error('invalid digest');
  const stat = await canonical(path, root);
  if (!stat.isFile() || stat.nlink !== 1 || stat.size > 1024 * 1024
      || --budget.files < 0 || (budget.bytes -= stat.size) < 0) throw Error('unsafe or oversized file');
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const opened = await file.stat();
    if (opened.dev !== stat.dev || opened.ino !== stat.ino || opened.nlink !== 1 || !opened.isFile())
      throw Error('trust file replaced');
    const bytes = Buffer.alloc(stat.size + 1);
    const { bytesRead } = await file.read(bytes);
    const content = bytes.subarray(0, bytesRead);
    if (bytesRead !== stat.size || createHash('sha256').update(content).digest('hex') !== hash)
      throw Error('trust content changed');
    return content;
  } finally { await file.close(); }
}

// Enumerate only to reject undeclared entries. Never derive trusted paths from disk.
async function packageTree(source, files, budget) {
  const directories = new Set([source]);
  for (const file of files) {
    for (let dir = dirname(file); dir !== source; dir = dirname(dir)) {
      if (directories.has(dir)) break;
      if (--budget.directories < 0) throw Error('package directory limit');
      directories.add(dir);
    }
  }
  const missing = new Set([...directories, ...files]);
  missing.delete(source);
  for (const dir of directories) {
    for await (const item of await opendir(dir)) {
      const path = join(dir, item.name);
      if (!missing.delete(path) || !(directories.has(path) ? item.isDirectory() : item.isFile()))
        throw Error('unreviewed package entry');
    }
  }
  if (missing.size) throw Error('missing package entry');
}

async function reviewed(path, hash, root, ownID) {
  const manifest = json(await checkedFile(path, hash, root, { files: 1, bytes: 256 * 1024 }));
  const { adapters, builtins } = manifest;
  if (manifest.version !== 1 || !Array.isArray(builtins) || !builtins.length || builtins.length > 255
      || !Array.isArray(adapters) || !adapters.length || adapters.length > 32) throw Error('manifest format');
  const expected = new Map(), sources = new Set();
  for (const id of builtins) {
    if (!identifier(id) || id === ownID || expected.has(id)) throw Error('invalid builtin');
    expected.set(id, null);
  }
  const budget = { files: 128, bytes: 8 * 1024 * 1024, directories: 128 };
  for (const adapter of adapters) {
    const { id, source, entry, files, operator_attestation } = adapter;
    if (!identifier(id) || id === ownID || expected.has(id) || sources.has(source)
        || adapter.contract !== 'read-only/1' || adapter.closure_complete !== true
        || typeof operator_attestation !== 'string' || !operator_attestation.trim()
        || !Array.isArray(files) || !files.length || files.length > budget.files) throw Error('unattested adapter');
    const info = await canonical(source, root);
    if (info.isFile() ? entry !== source : !info.isDirectory() || inside(source, root))
      throw Error('unsupported adapter source');
    const pinned = new Set();
    const pkg = join(source, 'package.json');
    for (const file of files) {
      if (pinned.has(file.path) || (info.isDirectory() && !inside(source, file.path)))
        throw Error('invalid closure');
      const content = await checkedFile(file.path, file.sha256, root, budget);
      pinned.add(file.path);
      if (info.isDirectory() && file.path === pkg) {
        const mapping = json(content).exports;
        if (typeof mapping !== 'string' || mapping !== './' + relative(source, entry) || entry === pkg)
          throw Error('unsupported package mapping');
      }
    }
    if (!pinned.has(entry)) throw Error('missing entry pin');
    if (info.isDirectory()) {
      if (!pinned.has(pkg)) throw Error('missing package pin');
      await packageTree(source, pinned, budget);
    }
    expected.set(id, source);
    sources.add(source);
  }
  return expected;
}

// The loader supplies active identities. A matching disk snapshot cannot
// establish which bytes are already in memory or how a plugin behaves.
export async function inventory(api, root, ownID, entry, path, hash) {
  const pinned = path !== undefined || hash !== undefined;
  const expected = pinned ? await reviewed(path, hash, root, ownID) : undefined;
  const { location, data } = await api.plugin.list();
  if (api.app?.version !== '2.2.5' || location?.directory !== root
      || api.options?.trustManifest !== path || api.options?.trustManifestSha256 !== hash
      || !Array.isArray(data) || data.length > 256) return;
  const seen = new Set();
  for (const item of data) {
    const { id, source, state } = item;
    if (!id || seen.has(id) || state?.status !== 'active') return;
    seen.add(id);
    if (id === ownID) {
      if (source.type !== 'local' || ![entry, dirname(entry)].includes(source.path)) return;
    } else if (source.type === 'builtin') {
      if (expected && expected.get(id) !== null) return;
    } else if (source.type !== 'local' || id === 'opencode.tool.shell' || !expected?.has(id)
        || typeof source.path !== 'string' || expected.get(id) !== source.path
        || [entry, dirname(entry)].includes(source.path)) return;
  }
  if (seen.has(ownID) && seen.has('opencode.tool.shell') && (!expected || seen.size === expected.size + 1))
    return JSON.stringify(data);
}
