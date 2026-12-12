// A deliberately narrow language for complete, quiet pytest assertion reports.
// Only source context is referential. The highlighted line and location stay literal.
const MAX_BYTES = 51200, MAX_LINES = 2000, MAX_REFERENCES = 128;
const PREFIX = '[[same as lines ';
const marker = /^\[\[same as lines ([1-9]\d{0,3})-([1-9]\d{0,3}) of this output\]\]$/;
const failure = /^FAILED ([\w./-]+\.py)((?:::\w+)+(?:\[[\w.-]+\])?)(?: - (?:assert \S.*|AssertionError(?:: .+)?))?$/;
const target = /^(?:\.\/)?[A-Za-z0-9_][\w.-]*(?:\/[\w-][\w.-]*)*\/?$/;
const nodeTarget = /^(?:\.\/)?[A-Za-z0-9_][\w.-]*(?:\/[\w-][\w.-]*)*\.py(?:::\w+)+(?:\[[\w.-]+\])?$/;

// Only recognize words combined by pytest's lower-case boolean operators.
// No shell expansion, escaping, concatenated quotes or marker calls.
function selection(value) {
  const token = /([\w][\w.:-]*|[()]) */y;
  let operand = true, depth = 0;
  while (token.lastIndex < value.length) {
    const word = token.exec(value)?.[1];
    if (!word) return false;
    if (word === 'and' || word === 'or') {
      if (operand) return false;
      operand = true;
    } else if (word === ')') {
      if (operand || !depth) return false;
      depth--;
    } else {
      if (!operand) return false;
      if (word === '(') {
        if (++depth > 16) return false;
      } else if (word !== 'not') operand = false;
    }
  }
  return !operand && !depth;
}

function pytest(command) {
  if (typeof command !== 'string' || command.length > 1024) return false;
  const match = /^(?:python3?(?: -B)? -m )?pytest +(.+\S|\S)$/.exec(command);
  if (!match) return false;
  const args = match[1], argument = /(?:'([^']+)'|"([^"]+)"|([^ '"]+))(?: +|$)/y;
  const seen = new Set();
  while (argument.lastIndex < args.length) {
    const part = argument.exec(args);
    if (!part) return false;
    const arg = part[1] ?? part[2] ?? part[3];
    if (target.test(arg) || nodeTarget.test(arg) && (part[3] === undefined || !arg.includes('['))) continue;
    if (part[3] === undefined || seen.has(arg)) return false;
    seen.add(arg);
    if (arg === '-k' || arg === '-m') {
      const filter = argument.exec(args);
      if (!filter || (filter[3] !== undefined && !/^\w[\w.:-]*$/.test(filter[3]))
          || !selection(filter[1] ?? filter[2] ?? filter[3])) return false;
    } else if (arg === '-p') {
      if (argument.exec(args)?.[3] !== 'no:cacheprovider') return false;
    } else if (!['-q', '--color=no', '--tb=long', '--no-header', '--disable-warnings'].includes(arg)) return false;
  }
  return seen.has('-q');
}

function linesOf(text) {
  if (typeof text !== 'string' || text.length > MAX_BYTES || !text.endsWith('\n')
      || Buffer.byteLength(text) > MAX_BYTES || /[\p{Cs}\p{Cf}\uFFFD\u2028\u2029\x00-\x09\x0b-\x1f\x7f-\x9f]/u.test(text)) return;
  const lines = text.slice(0, -1).split('\n');
  if (lines.length <= MAX_LINES && lines.every(line => line.length <= 2048)) return lines;
}

// References are 1-based, inclusive, and address literal lines BEFORE the first
// substitution. No dictionary, original text, or state from the encoder is needed.
export function decode(text) {
  const lines = linesOf(text);
  if (!lines) return;
  const out = [];
  let bytes = 0, first = lines.length, count = 0;
  for (const [index, line] of lines.entries()) {
    if (line.includes(PREFIX)) {
      const match = marker.exec(line);
      if (!match || ++count > MAX_REFERENCES) return;
      first = Math.min(first, index);
      const start = Number(match[1]) - 1, end = Number(match[2]);
      if (start >= end || end > first || out.length + end - start > MAX_LINES) return;
      for (let i = start; i < end; i++) {
        if (!lines[i].startsWith('    ')) return;
        bytes += Buffer.byteLength(lines[i]) + 1;
        out.push(lines[i]);
      }
    } else {
      bytes += Buffer.byteLength(line) + 1;
      out.push(line);
    }
    if (bytes > MAX_BYTES || out.length > MAX_LINES) return;
  }
  return out.join('\n') + '\n';
}

function frame(lines, offset) {
  let i = offset;
  // Optional per-frame argument values are always retained.
  if (/^[A-Za-z_]\w* = .+/.test(lines[i])) {
    if (lines[++i] !== '') return;
    i++;
  }
  const start = i;
  while (lines[i]?.startsWith('    ')) i++;
  const end = i, focus = lines[i++];
  if (!/^> +\S/.test(focus)) return;
  let assertion = false;
  if (/^E +(?:assert |AssertionError\b)/.test(lines[i])) {
    assertion = true;
    while (/^E(?: +.*)?$/.test(lines[i])) i++;
  }
  if (lines[i++] !== '') return;
  const location = lines[i++];
  const match = /^([\w./-]+\.py):([1-9]\d*): *(AssertionError)?$/.exec(location);
  if (!match || assertion !== !!match[3]) return;
  // Include BOTH boundaries in identity even though they remain visible.
  const key = JSON.stringify([location, focus, lines.slice(start, end)]);
  return { start, end, key, assertion, file: match[1], next: i };
}

function replacements(lines) {
  const progress = /^([.F]+) +\[100%\]$/.exec(lines[0]);
  let i = lines[1] === '' ? 2 : 1;
  if (!progress || !/^={3,} FAILURES ={3,}$/.test(lines[i++])) return;
  const failed = progress[1].split('F').length - 1;
  if (failed < 2 || failed > 64) return;
  const passed = progress[1].length - failed;
  const sources = new Map(), edits = [], titles = new Map();
  for (let n = 0; n < failed; n++) {
    const title = /^_{3,} (\w+(?:\.\w+)*(?:\[[\w.-]+\])?) _{3,}$/.exec(lines[i++]);
    if (!title || titles.has(title[1]) || lines[i++] !== '') return;
    for (let depth = 0; ; depth++) {
      if (depth >= 32) return;
      const item = frame(lines, i);
      if (!item) return;
      if (!depth) titles.set(title[1], item.file);
      i = item.next;
      if (!n) {
        if (sources.has(item.key)) return;
        sources.set(item.key, item);
      } else {
        const source = sources.get(item.key);
        if (source && item.end - item.start >= 2) {
          const ref = PREFIX + (source.start + 1) + '-' + source.end + ' of this output]]';
          if (lines.slice(item.start, item.end).join('\n').length > ref.length) edits.push({ ...item, ref });
          if (edits.length > MAX_REFERENCES) return;
        }
      }
      if (item.assertion) break;
      if (!/^_(?: _){4,} ?$/.test(lines[i++])) return;
    }
  }
  if (!/^={3,} short test summary info ={3,}$/.test(lines[i++])) return;
  for (const [title, file] of titles) {
    const match = failure.exec(lines[i++]);
    if (!match || match[1] !== file || match[2].slice(2).split('::').join('.') !== title) return;
  }
  const totals = failed + ' failed' + (passed ? ', ' + passed + ' passed' : '');
  if (i !== lines.length - 1 || !lines[i].startsWith(totals)
      || !/^(?:, [1-9]\d{0,8} deselected)? in \d+\.\d+s$/.test(lines[i].slice(totals.length))) return;
  return edits;
}

// Lexical units, not provider tokens. Charge the complete rendered output.
const units = text => text.match(/[\p{L}\p{N}_]+|[^ ]/gu).length;
export function compact(command, text) {
  if (!pytest(command)) return;
  const lines = linesOf(text);
  if (!lines || text.includes(PREFIX) || lines.slice(1).some(line => /\.\.\.|…|\btruncated\b/i.test(line))) return;
  const edits = replacements(lines);
  if (!edits?.length) return;
  const output = lines.slice();
  for (const { start, end, ref } of edits.reverse()) output.splice(start, end - start, ref);
  const copy = output.join('\n') + '\n';
  const before = Buffer.from(text), after = Buffer.byteLength(copy);
  const originalUnits = units(text), copyUnits = units(copy);
  if (before.length - after < Math.max(256, before.length / 10)
      || originalUnits - copyUnits < Math.max(64, originalUnits / 10)) return;
  const restored = decode(copy);
  if (restored === undefined || !Buffer.from(restored).equals(before)) return;
  return copy;
}
