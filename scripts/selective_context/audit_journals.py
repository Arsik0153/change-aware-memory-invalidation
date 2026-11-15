"""Reconstruct agent/tool spans and repeated reads from final public observations."""
import argparse
import collections
import json
import re
from pathlib import Path
import sqlite3


def audit(root):
    rows = []
    for path in sorted(Path(root).rglob('events.sqlite')):
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            events = [(t, k, json.loads(d)) for t, k, d in db.execute('select time_ns,kind,data from events order by seq')]
        finally:
            db.close()
        times = {k: t for t, k, _ in events}
        final = next((d for _, k, d in reversed(events) if k == 'terminal'), None)
        messages = {}
        for _, k, data in events:
            if k != 'response':
                continue
            try:
                response = json.loads(data['line'])
            except ValueError:
                continue
            if response.get('type') == 'assistant_observation':
                messages[response['id']] = response['message']
        reads, tools, output_chars = collections.Counter(), collections.Counter(), 0
        packet_path = path.parent / 'context.txt'
        packet = packet_path.read_text() if packet_path.exists() else ''
        packet_ranges = [(p, int(a), int(b)) for p, a, b in re.findall(
            r'([^\s]+):(\d+)-(\d+) sha256=', packet)]
        covered_reads = 0
        first_patch_ns = None
        before_patch_chars = 0
        parts = [part for message in messages.values() for part in message.get('content', [])
             if part.get('type') == 'tool']
        parts.sort(key=lambda p: p.get('time', {}).get('created', 0))
        for part in parts:
            if part.get('type') != 'tool':
                continue
            name = part.get('tool', part.get('name', 'unknown'))
            tools[name] += 1
            state = part.get('state', {})
            args = state.get('input', part.get('input', {}))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            if 'read' in name.casefold():
                reads[json.dumps(args, sort_keys=True)] += 1
            text = str(state.get('output', '')) + ''.join(
                c.get('text', '') for c in state.get('content', []) if c.get('type') == 'text')
            output_chars += len(text)
            if name in {'patch', 'edit', 'write'} and first_patch_ns is None:
                first_patch_ns = part.get('time', {}).get('created')
            elif first_patch_ns is None:
                before_patch_chars += len(text)
            match = re.match(r'Read file (.+), lines (\d+)-(\d+)', text)
            if match:
                p, lo, hi = match.group(1), int(match.group(2)), int(match.group(3))
                covered_reads += any(q == p and a <= lo and b >= hi for q, a, b in packet_ranges)
        spans = {}
        for name, start, end in [('capture', 'capture_input_started', 'prepared'),
                                  ('context', 'prepared', 'agent_started'),
                                  ('agent', 'agent_started', 'agent_finished'),
                                  ('finish', 'agent_finished', 'terminal')]:
            if start in times and end in times:
                spans[name] = (times[end] - times[start]) / 1e9
        rows.append({'journal': str(path.parent), 'spans_seconds': spans, 'tools': dict(tools),
                     'read_requests': sum(reads.values()),
                     'repeated_identical_reads': sum(n-1 for n in reads.values()),
                     'tool_output_chars': output_chars, 'tool_output_chars_before_first_patch': before_patch_chars,
                     'native_reads_fully_covered_by_initial_packet': covered_reads,
                     'quality': final.get('quality') if final else None,
                     'usage': final['telemetry']['total'] if final else None})
    return {'schema': 'cami-agent-cost-audit/1', 'rows': rows,
            'limitations': ['Only final public tool observations; identical read arguments do not prove identical bytes.',
                            'Tool replacement requires content matching and cannot be inferred from counts.',
                            'Agent span includes model, tools, transport and polling; not provider CPU time.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(audit(args.root), indent=2))
