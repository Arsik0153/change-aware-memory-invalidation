import { createHash } from 'node:crypto';
import path from 'node:path';

// These caches retain source provenance, never delivery or request coverage.
const originals = new WeakMap();
const sourceParts = new WeakMap();
const bytes = text => Buffer.byteLength(text, 'utf8');
const hash = text => createHash('sha256').update(text).digest('hex');

function canonical(file, workspace) {
  if (typeof file !== 'string' || !file || /[\\\r\n\0]/u.test(file)) return null;
  if (file.split('/').some(segment => segment === '.' || segment === '..' || !segment)) {
    if (!file.startsWith('/') || file.slice(1).split('/').some(segment => !segment || segment === '.' || segment === '..')) return null;
  }
  const relative = file.startsWith('/') ? path.posix.relative(workspace, file) : file;
  if (!relative || relative.startsWith('../') || relative === '..' || relative.startsWith('/')) return null;
  return relative;
}

function uncertainPath(file, workspace) {
  if (typeof file !== 'string' || !file || /[\\\r\n\0]/u.test(file)) return null;
  return canonical(path.posix.resolve(workspace, file), workspace);
}

function sourceLines(text) {
  if (typeof text !== 'string' || !text || text.includes('\r')) return null;
  const lines = text.split('\n');
  if (lines.at(-1) === '') lines.pop();
  return lines;
}

function physicalLineCount(text) {
  if (typeof text !== 'string' || !text) return 0;
  const lines = text.split(/\r\n|\r|\n/u);
  return lines.length - (/[\r\n]$/u.test(text) ? 1 : 0);
}

function conflictLines(source) {
  const lines = source.text.split(/\r\n|\r|\n/u);
  if (lines.at(-1) === '') lines.pop();
  return lines;
}

const spanSize = source => source.last - source.first + 1;

function selection(value, workspace) {
  if (value === null) return null;
  if (!value || typeof value.packet !== 'string' || !value.packet || typeof value.snapshot !== 'string' || !value.snapshot || /[\r\n\0]/u.test(value.snapshot) || !Array.isArray(value.sources)) throw new Error('invalid selection');
  const sources = value.sources.map(source => {
    const file = canonical(source.path, workspace);
    const lines = sourceLines(source.text);
    if (!file || file !== source.path || !Number.isSafeInteger(source.first) || source.first < 1 || !Number.isSafeInteger(source.last) || physicalLineCount(source.text) !== source.last - source.first + 1 || typeof source.rendered !== 'string' || !source.rendered.includes(source.text) || !value.packet.includes(source.rendered)) throw new Error('invalid selection source');
    return { ...source, path: file, lines };
  });
  return { ...value, sources };
}

function nativeRead(part, calls, workspace) {
  const call = calls.get(part.id);
  if (!call || part.name !== 'read' || part.name !== call.name || part.error || part.isError || part.truncated || part.result?.error || part.result?.isError || part.result?.truncated || part.result?.type !== 'text' || typeof part.result.value !== 'string') return null;
  const value = part.result.value;
  // Recognizable CR formats supply conflict evidence without authorizing reuse.
  const witness = !value.includes('\r');
  const raw = witness ? value.split('\n') : value.split(/\r\n|\r|\n/u);
  const originalHeader = raw[0];
  const header = /^Read file (.+), lines ([1-9]\d*)-([1-9]\d*)$/u.exec(raw.shift());
  if (!header) return null;
  const file = canonical(header[1], workspace);
  if (!file || file !== call.path) return null;
  const first = Number(header[2]), last = Number(header[3]);
  if (!Number.isSafeInteger(first) || !Number.isSafeInteger(last) || last < first) return null;
  const trailing = raw.at(-1) === '';
  if (trailing) raw.pop();
  if (raw.length !== last - first + 1) return null;
  const lines = [];
  for (let i = 0; i < raw.length; i++) {
    const prefix = `${first + i}: `;
    if (!raw[i].startsWith(prefix)) return null;
    lines.push(raw[i].slice(prefix.length));
  }
  return { path: file, first, last, lines, raw, header: originalHeader, trailing, witness };
}

function origins(messages, trusted, workspace) {
  const found = [], calls = new Map();
  const uncertainPaths = new Set();
  messages.forEach((message, messageIndex) => {
    if (!Array.isArray(message.content)) return;
    message.content.forEach((part, contentIndex) => {
      if (!part || typeof part !== 'object') return;
      if (message.role === 'assistant' && part.type === 'tool-call' && typeof part.id === 'string') {
        // Duplicate call IDs are ambiguous and cannot establish provenance.
        if (calls.has(part.id)) calls.set(part.id, null);
        else calls.set(part.id, part.name === 'read' ? { name: part.name, path: canonical(part.input?.path, workspace), uncertainPath: uncertainPath(part.input?.path, workspace) } : null);
      }
      if (message.role === 'tool' && part.type === 'tool-result') {
        const source = nativeRead(part, calls, workspace);
        if (source) found.push({ ...source, messageIndex, contentIndex, part, native: true });
        else {
          const call = calls.get(part.id);
          const directory = part.result?.type === 'text' && typeof part.result.value === 'string' && part.result.value.startsWith('Read directory ');
          if (call?.name === 'read' && call.uncertainPath && !directory) uncertainPaths.add(call.uncertainPath);
        }
      }
      if (message.role === 'user' && part.type === 'text') {
        let sources = sourceParts.get(part)?.text === part.text ? sourceParts.get(part).sources : null;
        for (const packet of trusted) if (part.text === packet.packet) sources = packet.sources;
        for (const source of sources ?? []) found.push({ ...source, lines: source.lines ?? conflictLines(source), messageIndex, contentIndex, part, native: false, witness: Boolean(source.lines) });
      }
    });
  });
  return { sources: found, uncertainPaths };
}

// Index exact strings by canonical path and physical line without serializing tuples.
function addVersions(index, origin, omitted) {
  if (!index.has(origin.path)) index.set(origin.path, new Map());
  const file = index.get(origin.path);
  origin.lines.forEach((text, offset) => {
    if (omitted?.[offset]) return;
    const number = origin.first + offset;
    if (!file.has(number)) file.set(number, new Set());
    file.get(number).add(text);
  });
  return file;
}

function coverageOf(found, removedByPart) {
  const coverage = new Map();
  for (const origin of found) if (origin.witness) addVersions(coverage, origin, removedByPart?.get(origin.part)?.covered);
  return coverage;
}

function repetitionCandidates(found, countPairs) {
  // Without token counts no replacement can satisfy the strict savings check.
  if (typeof countPairs !== 'function') return [];
  const witnessed = new Set(), repeated = new Set();
  for (const origin of found) {
    if (!origin.witness) continue;
    if (origin.native && witnessed.has(origin.path)) repeated.add(origin.path);
    witnessed.add(origin.path);
  }
  // Keep the entire history of each candidate path, including non-witness conflicts.
  return found.filter(origin => repeated.has(origin.path));
}

const containsPacket = (message, packet) => message?.role === 'user' && message.content?.some?.(part => part.type === 'text' && part.text === packet);
const containsStamp = (message, stamp) => Array.isArray(message?.content) && message.content.length === 1 && containsPacket(message, stamp);

function sourceMessage(text, sources) {
  const part = { type: 'text', text };
  sourceParts.set(part, { text, sources });
  return { role: 'user', content: [part] };
}

async function counts(countPairs, pairs) {
  if (!pairs.length) return [];
  if (typeof countPairs !== 'function') return pairs.map(() => ({ before: 0, after: 0 }));
  const result = await countPairs(pairs);
  if (!Array.isArray(result) || result.length !== pairs.length || result.some(pair => !Number.isSafeInteger(pair.before) || pair.before < 0 || !Number.isSafeInteger(pair.after) || pair.after < 0)) throw new Error('invalid tokenizer result');
  return result;
}

function restore(messages) {
  return messages.map(message => {
    if (!Array.isArray(message.content)) return message;
    const content = message.content.map(part => {
      const known = originals.get(part);
      return known && known.rendered === JSON.stringify(part) ? known.original : part;
    });
    return content.some((part, index) => part !== message.content[index]) ? { ...message, content } : message;
  });
}

function describe(origin) {
  return { path: origin.path, first: origin.first, last: origin.last,
    message: origin.messageIndex, content: origin.contentIndex,
    sha256: hash(origin.lines.join('\n')), witness: origin.witness };
}

/** Project only source with a complete witness in this request. Input stays immutable. */
export async function projectContext(messages, { workspace, initial = null, current = null, budget = 1800, countPairs, task } = {}) {
  const audit = { status: 'pass-through', emittedLines: 0, reusedLines: 0, beforeBytes: 0, afterBytes: 0, sourceUpdate: 'none', origins: [], removals: [], unknownReferences: 0 };
  let baseline, fresh;
  try {
    if (!Array.isArray(messages) || messages.some(message => !message || typeof message !== 'object' || (Array.isArray(message.content) && message.content.some(part => !part || typeof part !== 'object'))) || typeof workspace !== 'string' || !workspace.startsWith('/') || path.posix.resolve(workspace) !== workspace || !Number.isSafeInteger(budget) || budget < 1 || (task !== undefined && typeof task !== 'string')) throw new Error('invalid input');
    baseline = selection(initial, workspace);
    fresh = selection(current, workspace);
    audit.beforeBytes = bytes(JSON.stringify(messages));
  } catch {
    return { messages, audit: { ...audit, status: 'invalid-input' } };
  }
  let assembled = restore(messages);
  const trusted = [baseline, fresh].filter(Boolean);
  const stamp = fresh ? `CAMI current source snapshot ${fresh.snapshot.slice(0, 12)}\n` : null;
  audit.snapshot = fresh?.snapshot ?? baseline?.snapshot;
  if (baseline) {
    let insertion = task === undefined ? 0 : assembled.length;
    if (task !== undefined && stamp && containsStamp(assembled.at(-1), stamp)) insertion--;
    if (task !== undefined) for (let index = assembled.length - 1; index >= 0; index--) {
      if (containsPacket(assembled[index], task)) { insertion = index; break; }
    }
    const present = task === undefined ? assembled.some(message => containsPacket(message, baseline.packet)) : containsPacket(assembled[insertion - 1], baseline.packet);
    if (!present) {
      assembled = [...assembled.slice(0, insertion), sourceMessage(baseline.packet, baseline.sources), ...assembled.slice(insertion)];
      audit.emittedLines += baseline.sources.reduce((n, source) => n + spanSize(source), 0);
    }
  }
  let evidence = origins(assembled, trusted, workspace);
  const selectedPaths = fresh && new Set(fresh.sources.map(source => source.path));
  const retainedOrigins = selectedPaths ? evidence.sources.filter(origin => selectedPaths.has(origin.path)) : [];
  const retainedVersions = new Map();
  for (const origin of retainedOrigins) addVersions(retainedVersions, origin);
  const unambiguous = source => (source.lines ?? conflictLines(source)).every((text, offset) => {
    const versions = retainedVersions.get(source.path)?.get(source.first + offset);
    return !evidence.uncertainPaths.has(source.path) && versions?.size === 1 && versions.has(text);
  });
  if (fresh && baseline && fresh.snapshot === baseline.snapshot && fresh.packet === baseline.packet && assembled.some(message => containsPacket(message, fresh.packet)) && fresh.sources.every(unambiguous)) {
    // The full current packet was just verified or reinserted in this request.
    if (!containsStamp(assembled.at(-1), stamp)) {
      assembled.push(sourceMessage(stamp, []));
      // Only a stamp that is itself a trusted packet can contribute new origins.
      if (stamp === fresh.packet) evidence = origins(assembled, trusted, workspace);
    }
    audit.sourceUpdate = 'already-current';
    audit.reusedLines += fresh.sources.reduce((n, source) => n + spanSize(source), 0);
  } else if (fresh) {
    const retained = coverageOf(retainedOrigins);
    const missing = [], receipts = [];
    for (const source of fresh.sources) {
      if (!source.lines) continue;
      const versions = retainedVersions.get(source.path);
      const witnesses = retained.get(source.path);
      const uncertain = evidence.uncertainPaths.has(source.path);
      let run = null;
      source.lines.forEach((text, offset) => {
        const number = source.first + offset;
        if (!uncertain && versions?.get(number)?.size === 1 && witnesses?.get(number)?.has(text)) { receipts.push(number); run = null; return; }
        if (!run) { run = { path: source.path, first: number, last: number, lines: [] }; missing.push(run); }
        run.last = number; run.lines.push(text);
      });
    }
    const chunks = missing.map(source => ({ ...source, text: source.lines.join('\n') + '\n' }));
    const delta = `CAMI current source snapshot ${fresh.snapshot.slice(0, 12)}\n` + chunks.map(source => `source ${source.path}:${source.first}-${source.last}\n${source.text}`).join('') + (receipts.length ? `[${receipts.length} selected lines unchanged; full source retained in this request]\n` : '');
    const [cost] = await counts(countPairs, [{ before: fresh.packet, after: delta }]);
    const useDelta = fresh.sources.length > 0 && fresh.sources.every(source => source.lines) && typeof countPairs === 'function' && cost.after <= budget && cost.after <= cost.before && bytes(delta) <= bytes(fresh.packet);
    assembled.push(sourceMessage(useDelta ? delta : fresh.packet, useDelta ? chunks : fresh.sources));
    audit.sourceUpdate = useDelta ? (missing.length ? 'delta' : 'unchanged') : 'full-fallback';
    audit.emittedLines += (useDelta ? chunks : fresh.sources).reduce((n, source) => n + spanSize(source), 0);
    audit.reusedLines += useDelta ? receipts.length : 0;
    evidence = origins(assembled, trusted, workspace);
  }
  const found = evidence.sources;
  audit.uncertainPaths = [...evidence.uncertainPaths].sort();
  // References point above, so later versions do not invalidate earlier ones.
  const versions = new Map();
  const retained = new Map(), proposals = [];
  const candidates = repetitionCandidates(found, countPairs);
  for (const origin of candidates) {
    const file = addVersions(versions, origin);
    if (!origin.witness) continue;
    const prior = retained.get(origin.path);
    const uncertain = evidence.uncertainPaths.has(origin.path);
    const covered = origin.lines.map((text, offset) => {
      const number = origin.first + offset;
      return !uncertain && file.get(number).size === 1 && prior?.get(number)?.has(text) === true;
    });
    if (origin.native && covered.some(Boolean)) {
      const rendered = [], removed = [];
      for (let i = 0; i < covered.length;) {
        if (!covered[i]) { rendered.push(origin.raw[i]); i++; continue; }
        const start = i;
        while (i < covered.length && covered[i]) i++;
        rendered.push(`[CAMI repeated ${origin.path}:${origin.first + start}-${origin.first + i - 1}; full source retained above]`);
        removed.push({ first: origin.first + start, last: origin.first + i - 1 });
      }
      const after = origin.header + '\n' + rendered.join('\n') + (origin.trailing ? '\n' : '');
      proposals.push({ origin, before: origin.part.result.value, after, covered, removed });
      // Only unremoved lines become witnesses for later proposals.
      addVersions(retained, origin, covered);
    } else addVersions(retained, origin);
  }
  const costs = await counts(countPairs, proposals.map(({ before, after }) => ({ before, after })));
  const accepted = proposals.filter((proposal, index) => bytes(proposal.after) < bytes(proposal.before) && costs[index].after < costs[index].before);
  const removedByPart = new Map(accepted.map(proposal => [proposal.origin.part, proposal]));
  if (accepted.length) {
    const finalCoverage = coverageOf(candidates, removedByPart);
    for (const { origin, covered } of accepted) {
      const file = finalCoverage.get(origin.path);
      if (covered.some((isRemoved, offset) => isRemoved && !file?.get(origin.first + offset)?.has(origin.lines[offset]))) {
        return { messages, audit: { ...audit, status: 'invalid-final-origin' } };
      }
    }
  }
  const output = assembled.map(message => {
    if (!Array.isArray(message.content)) return message;
    let changed = false;
    const content = message.content.map(part => {
      const proposal = removedByPart.get(part);
      if (!proposal) return part;
      changed = true;
      const replacement = { ...part, result: { ...part.result, value: proposal.after } };
      originals.set(replacement, { original: part, rendered: JSON.stringify(replacement) });
      audit.reusedLines += proposal.covered.filter(Boolean).length;
      audit.removals.push({ ...describe(proposal.origin), intervals: proposal.removed.map(interval => ({ ...interval,
        sha256: hash(proposal.origin.lines.slice(interval.first - proposal.origin.first, interval.last - proposal.origin.first + 1).join('\n')) })), afterSha256: hash(proposal.after) });
      return replacement;
    });
    return changed ? { ...message, content } : message;
  });
  audit.origins = found.flatMap(origin => {
    const kept = [];
    for (let offset = 0; offset < origin.lines.length;) {
      if (removedByPart.get(origin.part)?.covered[offset]) { offset++; continue; }
      const start = offset;
      while (offset < origin.lines.length && !removedByPart.get(origin.part)?.covered[offset]) offset++;
      if (origin.native) audit.emittedLines += offset - start;
      kept.push(describe({ ...origin, first: origin.first + start, last: origin.first + offset - 1, lines: origin.lines.slice(start, offset) }));
    }
    return kept;
  });
  for (const message of output) for (const part of Array.isArray(message.content) ? message.content : []) if (part.result?.type === 'text' && typeof part.result.value === 'string' && part.result.value.includes('[CAMI repeated ') && (!originals.has(part) || originals.get(part).rendered !== JSON.stringify(part))) audit.unknownReferences++;
  audit.afterBytes = bytes(JSON.stringify(output));
  audit.status = 'projected';
  return { messages: output, audit };
}
