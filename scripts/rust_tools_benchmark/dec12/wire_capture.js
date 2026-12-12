import { spawn } from 'node:child_process';
import { appendFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

// Installed identically in both arms. Never reads auth, URL, headers or responses.
// Cloning a request leaves the original request and transport untouched.
export async function setupCapture(api) {
  const directory = path.dirname(fileURLToPath(import.meta.url));
  const child = spawn('/usr/local/bin/python', ['-B', '-I', '-S', path.join(directory, 'wire_counter.py')], {
    cwd: '/', stdio: ['pipe', 'pipe', 'pipe'], env: { PATH: '/usr/local/bin:/usr/bin:/bin',
      PYTHONDONTWRITEBYTECODE: '1',
      ...(process.env.CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256 ? {
        CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256: process.env.CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256 } : {}) },
  });
  child.stderr.resume();
  child.stdout.setEncoding('utf8');
  let buffer = '', pending, failed = false, sequence = 0, queue = Promise.resolve();
  const fail = () => { failed = true; pending?.reject(new Error('wire counter unavailable')); };
  child.on('error', fail);
  child.on('exit', fail);
  child.stdout.on('data', chunk => {
    buffer += chunk;
    if (buffer.length > 1024 * 1024) { fail(); child.kill('SIGKILL'); return; }
    while (buffer.includes('\n')) {
      const end = buffer.indexOf('\n');
      const line = buffer.slice(0, end); buffer = buffer.slice(end + 1);
      try { pending?.resolve(JSON.parse(line)); } catch { fail(); }
    }
  });
  const receive = action => new Promise((resolve, reject) => {
    if (failed) { reject(new Error('wire counter unavailable')); return; }
    const timer = setTimeout(() => { fail(); reject(new Error('wire counter timeout')); }, 10000);
    pending = { resolve: value => { clearTimeout(timer); pending = undefined; resolve(value); },
      reject: error => { clearTimeout(timer); pending = undefined; reject(error); } };
    action?.();
  });
  const ready = await receive();
  if (!ready.ready) throw new Error('wire counter initialization');
  const output = process.env.CAMI_WIRE_COUNTS_FILE || '/state/evidence/provider-request-counts.jsonl';
  await api.session.hook('http.request', async event => {
    const next = queue.then(async () => {
      const started = performance.now();
      const entered = Date.now();
      const raw = await event.request.clone().text();
      if (Buffer.byteLength(raw) > 16 * 1024 * 1024) throw new Error('wire request limit');
      const result = await receive(() => child.stdin.write(JSON.stringify(raw) + '\n'));
      await appendFile(output, JSON.stringify({ ...result, hook_sequence: ++sequence,
        hook_before_delivery: true, hook_entered_unix_ms: entered,
        hook_pre_record_seconds: (performance.now() - started) / 1000 }) + '\n', { mode: 0o600 });
      if (result.capture_failed) throw new Error('wire capture failed');
      if (result.tool_inventory_matches_expected === false) throw new Error('wire tool inventory mismatch');
    });
    queue = next.catch(() => {});
    await next;
  });
  return () => { child.kill('SIGKILL'); };
}
