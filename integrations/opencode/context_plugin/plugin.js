import { spawn } from 'node:child_process';
import { appendFile, readFile, realpath } from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { projectContext, validateCounts } from './projection.js';

const hash = value => createHash('sha256').update(value).digest('hex');

function encodeRequest(request) {
  const input = JSON.stringify(request);
  if (Buffer.byteLength(input) > 4 * 1024 ** 2) throw new Error('bridge input bound');
  return input;
}

export async function pythonBridge(request, python = process.env.CAMI_CONTEXT_PYTHON || 'python3') {
  return runPython(encodeRequest(request), python);
}

function runPython(input, python) {
  return new Promise((resolve, reject) => {
    const child = spawn(python, ['-I', '-B', '-m', 'cami.opencode.context_builder'], { stdio: ['pipe', 'pipe', 'pipe'] });
    const chunks = [];
    let size = 0, errorSize = 0;
    const timer = setTimeout(() => child.kill('SIGKILL'), 30000);
    child.stdout.on('data', chunk => {
      size += chunk.length;
      if (size > 8 * 1024 ** 2) child.kill('SIGKILL');
      else chunks.push(chunk);
    });
    child.stderr.on('data', chunk => { errorSize += chunk.length; });
    child.on('error', error => { clearTimeout(timer); reject(error); });
    child.on('close', code => {
      clearTimeout(timer);
      if (code !== 0 || size > 8 * 1024 ** 2) return reject(new Error(`bridge failed (${code}, ${errorSize} stderr bytes)`));
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); } catch { reject(new Error('bridge JSON')); }
    });
    child.stdin.on('error', () => {});
    child.stdin.end(input);
  });
}

async function countBatch(cache, bridge, activation, python, current, pairs) {
  const request = { op: 'count', pairs };
  // Only the built-in bridge can promise deterministic counts. Require a
  // fresh selection from the pinned runtime, even for an exact batch hit.
  const runtime = current?.countRuntime;
  const reusable = bridge === pythonBridge && path.isAbsolute(python) &&
    python === process.env.CAMI_CONTEXT_PYTHON && current?.audit?.tokenizer === 'o200k_base' &&
    typeof runtime === 'string' && /^[a-f0-9]{64}$/u.test(runtime) && pairs.length <= 128;
  const input = reusable ? encodeRequest(request) : null;
  const key = reusable ? hash(JSON.stringify([activation, python, runtime, hash(input)])) : null;
  if (key && cache.has(key)) return cache.get(key);

  const result = reusable ? await runPython(input, python) : await bridge(request);
  if (result.schema !== 'cami-token-pairs/1') throw new Error('token schema');
  if (bridge === pythonBridge && (result.tokenizer !== 'o200k_base' ||
      (reusable && result.countRuntime !== runtime))) throw new Error('token runtime');
  if (key) {
    validateCounts(result.counts, pairs.length);
    // Keep only completed numeric results, never source, promises or extra response fields.
    if (cache.size >= 8) cache.delete(cache.keys().next().value);
    cache.set(key, result.counts.map(({ before, after }) => ({ before, after })));
  }
  return result.counts;
}

async function registryProfile(event) {
  const directory = process.env.CAMI_CONTEXT_PROFILES;
  if (!directory || !path.isAbsolute(directory)) return null;
  if (typeof event.sessionID !== 'string' || !/^ses[a-zA-Z0-9_-]+$/u.test(event.sessionID)) return null;
  try { return JSON.parse(await readFile(path.join(directory, `${event.sessionID}.json`), 'utf8')); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
}

function validateProfile(profile, event) {
  if (profile.schema !== 'cami-native-context/1' || profile.sessionID !== event.sessionID ||
      typeof profile.activation !== 'string' || !profile.activation ||
      !['plain', 'initial', 'working-set', 'incremental'].includes(profile.mode) ||
      !path.isAbsolute(profile.workspace ?? '') || !path.isAbsolute(profile.state ?? '') ||
      !path.isAbsolute(profile.auditFile ?? '') ||
      typeof profile.task !== 'string' || !profile.task.trim() ||
      !Number.isSafeInteger(profile.budget) || profile.budget < 100 || profile.budget > 8000) throw new Error('profile binding');
  const model = event.model;
  if (profile.model !== 'openai/gpt-6.1-sol#high' || model?.providerID !== 'openai' ||
      (model.id ?? model.modelID) !== 'gpt-6.1-sol' || model.variant !== 'high') throw new Error('model binding');
  return JSON.stringify([profile.activation, profile.sessionID, profile.workspace, profile.state, profile.task, profile.budget, profile.mode, profile.model]);
}

/** Opt-in only. No delivery ledger: each omission needs source in this request. */
export function createContextPlugin({ resolveProfile = registryProfile, bridge = pythonBridge,
  report = async (profile, audit) => {
    if (profile?.auditFile) await appendFile(profile.auditFile, JSON.stringify(audit) + '\n', { mode: 0o600 });
  } } = {}) {
  const initial = new Map();
  const countCache = new Map();
  // Operational audit sinks only; never a source-delivery or coverage ledger.
  const registered = new Map();
  return { id: 'cami.source_context', setup: async api => {
    await api.session.hook('context', async event => {
      const started = performance.now();
      const prior = registered.get(event.sessionID);
      const sequence = (prior?.sequence ?? 0) + 1;
      if (prior) prior.sequence = sequence;
      let sink = prior?.profile;
      const record = audit => report(sink, { ...audit, sessionID: event.sessionID,
        requestSequence: sequence });
      let profile;
      try {
        profile = await resolveProfile(event);
        if (!profile) {
          if (prior) await record({ status: 'unregistered', elapsedMs: performance.now() - started });
          return;
        }
        const identity = validateProfile(profile, event);
        if (await realpath(profile.workspace) !== profile.workspace) throw new Error('workspace binding');
        sink = profile;
        if (registered.size >= 128 && !registered.has(event.sessionID)) registered.delete(registered.keys().next().value);
        registered.set(event.sessionID, { profile, sequence });
        // Codex OAuth rejects the public API's truncation parameter. Use its
        // admitted default context-limit errors; explicit truncation is unsafe.
        if (event.options.truncation !== undefined && event.options.truncation !== 'disabled') throw new Error('truncation policy');
        delete event.options.truncation;
        if (profile.mode === 'plain') {
          await record({ status: 'plain', elapsedMs: performance.now() - started });
          return;
        }
        const request = { op: 'select', workspace: profile.workspace, state: profile.state,
          task: profile.task, budget: profile.budget, incremental: profile.mode === 'incremental' };
        const python = process.env.CAMI_CONTEXT_PYTHON ?? '';
        const activation = hash(identity);
        const cold = !initial.has(identity);
        if (cold) {
          if (initial.size >= 128) initial.delete(initial.keys().next().value);
          const promise = bridge(request).catch(error => { initial.delete(identity); throw error; });
          initial.set(identity, promise);
        }
        const baseline = await initial.get(identity);
        const current = profile.mode === 'initial' ? null : cold ? baseline : await bridge(request);
        const countPairs = pairs => countBatch(countCache, bridge, activation, python, current, pairs);
        const result = await projectContext(event.messages, { workspace: profile.workspace,
          initial: baseline, current, budget: profile.budget, task: profile.task,
          // Initial is the selective-only ablation: native results stay intact.
          countPairs: profile.mode === 'initial' ? undefined : countPairs });
        if (result.audit.status !== 'projected') throw new Error('projection rejected');
        await record({ ...result.audit, activation,
          mode: profile.mode, snapshot: current?.snapshot ?? baseline.snapshot,
          retrievalMode: (current ?? baseline).mode,
          packetTokens: (current ?? baseline).audit?.tokens,
          selectedBlocks: (current ?? baseline).audit?.blocks,
          elapsedMs: performance.now() - started });
        event.messages = result.messages;
      } catch (error) {
        // Preserve native messages; never report a failed optimization as success.
        sink ??= profile;
        try { await record({ status: 'failed-open', error: error.name,
          elapsedMs: performance.now() - started }); } catch { /* Native requests remain usable if audit storage fails. */ }
      }
    });
  } };
}

export default createContextPlugin();
