// Opt-in recoverable retention. All boundary facts come from supported session APIs.
import { spawn } from 'node:child_process';
import { appendFile, realpath } from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { historyAllowed } from './permissions.js';
import { project } from './projection.js';
import { adaptersKnown } from './admission.js';
const FRAME = 8 * 1024 * 1024;
const sha = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');

function companion(binary, root, archive, prefix) {
  let active, stopped = false, sequence = 0, queue = Promise.resolve();
  const start = () => {
    const running = spawn(binary, ['--root', root, '--history-root', archive, '--retention-stdio', '--tool-prefix', prefix],
      { stdio: ['pipe', 'pipe', 'pipe'], env: { PATH: process.env.PATH || '/usr/bin:/bin',
        ...(process.env.LD_LIBRARY_PATH ? { LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH } : {}) } });
    const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
    let pending;
    const connection = { request, disconnect };
    function disconnect(reason) {
      if (active !== connection) return;
      active = undefined;
      pending?.reject(new Error(reason));
      pending = undefined;
      running.kill('SIGKILL');
    }
    function request(id, message) {
      const timer = setTimeout(() => disconnect('companion timeout'), 10000);
      return new Promise((resolve, reject) => {
        pending = { id, resolve, reject, bytes: 0 };
        try {
          running.stdin.write(message, error => { if (error) disconnect('companion write'); });
        } catch { disconnect('companion write'); }
      }).finally(() => clearTimeout(timer));
    }
    running.stdout.on('data', chunk => {
      if (active !== connection) return;
      if (!pending) return disconnect('unsolicited companion response');
      pending.bytes += chunk.length;
      if (pending.bytes > FRAME) return disconnect('companion response limit');
      // One request is outstanding. LF must be the last byte in its final chunk.
      const end = chunk.indexOf(0x0a);
      if (end >= 0 && end !== chunk.length - 1) return disconnect('extra companion output');
      let response;
      try {
        // Carry incomplete UTF-8 sequences across reads, flush at LF and join at most once.
        let text = decoder.decode(chunk, { stream: end < 0 });
        if (end < 0 || pending.parts) {
          (pending.parts ??= []).push(text);
          if (end < 0) return;
          text = pending.parts.join('');
        }
        response = JSON.parse(text);
      } catch { return disconnect('companion JSON'); }
      if (response?.id !== pending.id || !Array.isArray(response.result?.messages)) {
        return disconnect('companion response identity');
      }
      pending.resolve(response.result);
      pending = undefined;
    });
    // Never log source or transport data from stderr.
    running.stderr.resume();
    running.stdin.on('error', () => disconnect('companion write'));
    running.stdout.on('error', () => disconnect('companion read'));
    running.stderr.on('error', () => disconnect('companion stderr'));
    running.on('error', () => disconnect('companion spawn'));
    // The process can exit before the last stdout bytes reach the reader.
    running.stdout.on('end', () => disconnect('companion EOF'));
    running.on('close', () => disconnect('companion exit'));
    return connection;
  };
  return {
    prepare(value) {
      const next = queue.then(async () => {
        if (stopped) throw new Error('companion stopped');
        const id = ++sequence; const message = JSON.stringify({ ...value, id }) + '\n';
        // UTF-8 uses at most three bytes per UTF-16 code unit (four per surrogate pair).
        if (message.length * 3 > FRAME && Buffer.byteLength(message) > FRAME) throw new Error('companion request limit');
        active ??= start();
        return active.request(id, message);
      });
      queue = next.catch(() => {}); return next;
    },
    stop() { stopped = true; active?.disconnect('companion stopped'); },
  };
}

export default { id: 'cami.working_set', setup: async api => {
  const binary = process.env.CAMI_RETENTION_BINARY;
  const root = process.env.CAMI_RETENTION_ROOT;
  const archive = process.env.CAMI_RETENTION_ARCHIVE;
  const prefix = process.env.CAMI_RETENTION_TOOL_PREFIX || 'cami_code_';
  if (![binary, root, archive].every(value => typeof value === 'string' && path.isAbsolute(value))) return;
  if (await realpath(root) !== root) return;
  const auditPath = process.env.CAMI_RETENTION_AUDIT || path.join(archive, 'audit.jsonl');
  const trustManifest = process.env.CAMI_RETENTION_TRUST_MANIFEST;
  const client = companion(binary, root, archive, prefix);
  const events = new Map();
  let disposed = false;
  const source = await api.event.subscribe({ types: ['session.execution.succeeded', 'session.execution.failed',
    'session.execution.interrupted', 'session.compaction.started', 'session.compaction.ended', 'session.compaction.failed'] });
  const listener = (async () => {
    for await (const event of source) {
      if (disposed) break;
      const sid = event?.data?.sessionID;
      if (!sid || typeof event.id !== 'string') continue;
      if (!events.has(sid)) { if (events.size >= 128) events.delete(events.keys().next().value); events.set(sid, new Map()); }
      const entries = events.get(sid); const old = entries.get(event.id);
      if (old && JSON.stringify(old) !== JSON.stringify(event)) entries.set(event.id, { id: event.id, conflicting: true });
      else entries.set(event.id, event);
      if (entries.size > 256) { entries.clear(); entries.set('invalidated', { id: 'invalidated', conflicting: true }); }
    }
  })().catch(() => { events.clear(); });
  await api.session.hook('context', async event => {
    const started = performance.now();
    const original = event.messages;
    let originalHash;
    let stage = 'serialize';
    const record = value => appendFile(auditPath, JSON.stringify({ ...value, session_id: event.sessionID,
      elapsed_ms: performance.now() - started }) + '\n', { mode: 0o600 });
    try {
      originalHash = sha(original);
      stage = 'session';
      const session = await api.session.get({ sessionID: event.sessionID });
      if (session?.location?.directory !== root) return;
      if (!await adaptersKnown(api, trustManifest)) {
        await record({ status: 'no-op', reason: 'unsupported OpenCode or external adapter inventory' }); return;
      }
      if (!event.tools?.[prefix + 'code_history']) {
        await record({ status: 'no-op', reason: 'history tool not exposed' }); return;
      }
      const raw = await api.session.context({ sessionID: event.sessionID });
      if (!Array.isArray(raw)) throw new Error('raw session context type');
      stage = 'prepare';
      const result = await client.prepare({ session_id: event.sessionID, raw,
        messages: original, events: [...(events.get(event.sessionID)?.values() || [])] });
      if (result.audit?.status !== 'projected') { await record(result.audit); return; }
      stage = 'projection';
      const projected = project(original, result);
      if (result.audit?.status === 'projected') {
        const namespace = event.tools[prefix + 'code_history']?.input?.['x-cami-history-namespace'];
        if (typeof namespace !== 'string' || namespace !== result.archive_namespace) {
          await record({ status: 'no-op', reason: 'history archive namespace mismatch' }); return;
        }
        const refs = result.audit.archive_refs;
        if (!Array.isArray(refs) || !refs.length || refs.length > 128) throw new Error('archive reference contract');
        stage = 'permission';
        for (const reference of refs) {
          if (!/^[a-f0-9]{64}$/.test(reference)
              || !await historyAllowed(api, event.sessionID, event.agent, prefix + 'code_history', reference, raw.findLast(m => m.type === 'user')?.id)) {
            await record({ status: 'no-op', reason: 'history recovery not currently permitted' }); return;
          }
        }
      }
      stage = 'publish';
      if (!await adaptersKnown(api, trustManifest)) throw new Error('adapter inventory changed during prepare');
      if (sha(event.messages) !== originalHash) throw new Error('context changed during prepare');
      await record(result.audit);
      // Copy returned arrays only. The session's original persisted messages remain intact.
      event.messages = projected;
    } catch (error) {
      // Preserve the actual incoming context, not an earlier pre-redaction copy.
      const reason = /^cami_projection_(missing|unsafe|mismatch)$/.test(error.code) ? error.code : error.name;
      try { await record({ status: 'failed-open', reason, stage, original_messages_sha256: originalHash }); } catch {}
    }
  });
  return () => { disposed = true; client.stop(); source.return?.(); };
} };
