// Opt-in recoverable retention. All boundary facts come from supported session APIs.
import { spawn } from 'node:child_process';
import { appendFile, realpath } from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { historyAllowed } from './permissions.js';
import { prepareProjection, project } from './projection.js';
import { adaptersKnown } from './admission.js';
const FRAME = 8 * 1024 * 1024;
const sha = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');

function companion(binary, root, archive, prefix) {
  let child, buffer = '', pending, sequence = 0, queue = Promise.resolve();
  const stop = () => { child?.kill('SIGKILL'); child = undefined; buffer = ''; };
  const start = () => {
    if (child) return;
    const running = spawn(binary, ['--root', root, '--history-root', archive, '--retention-stdio', '--tool-prefix', prefix],
      { stdio: ['pipe', 'pipe', 'pipe'], env: { PATH: process.env.PATH || '/usr/bin:/bin',
        ...(process.env.LD_LIBRARY_PATH ? { LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH } : {}) } });
    child = running;
    running.stdout.setEncoding('utf8');
    running.stdout.on('data', chunk => {
      if (child !== running) return;
      buffer += chunk;
      if (Buffer.byteLength(buffer) > FRAME) { pending?.reject(new Error('companion response limit')); stop(); return; }
      const end = buffer.indexOf('\n');
      if (end < 0) return;
      const line = buffer.slice(0, end); buffer = buffer.slice(end + 1);
      try { pending?.resolve(JSON.parse(line)); } catch { pending?.reject(new Error('companion JSON')); }
    });
    // Never log source or transport data from stderr.
    running.stderr.resume();
    running.on('error', () => { if (child !== running) return; pending?.reject(new Error('companion spawn')); stop(); });
    running.on('exit', () => { if (child !== running) return; pending?.reject(new Error('companion exit')); child = undefined; });
  };
  return {
    prepare(value) {
      const next = queue.then(async () => {
        start(); const id = ++sequence; const message = JSON.stringify({ ...value, id }) + '\n';
        if (Buffer.byteLength(message) > FRAME) throw new Error('companion request limit');
        let timer;
        try {
          const response = await new Promise((resolve, reject) => {
            pending = { resolve, reject };
            timer = setTimeout(() => { reject(new Error('companion timeout')); stop(); }, 10000);
            child.stdin.write(message, error => { if (error) reject(new Error('companion write')); });
          });
          if (response.id !== id || !response.result || !Array.isArray(response.result.messages)) throw new Error('companion response identity');
          return response.result;
        } finally { clearTimeout(timer); pending = undefined; }
      });
      queue = next.catch(() => {}); return next;
    }, stop,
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
      const result = await prepareProjection(client, { session_id: event.sessionID, raw,
        messages: original, events: [...(events.get(event.sessionID)?.values() || [])] }, FRAME);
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
