"""Sealed development pilot: five alternating pairs, source-only memory, fresh sessions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / 'reports/selective-context-20261115'
RUN = ROOT / 'runs/selective-context-pilot'
SOURCE = '''from decimal import Decimal

def parse_percentage(value):
    return float(value)

def unrelated_checksum(text):
    return sum(map(ord, text)) % 256
'''
TASK = 'Fix src/percent.py parse_percentage(value): accept strings with optional outer whitespace and a mandatory trailing percent sign, parse the number as Decimal, divide by 100, return Decimal exactly. Accept a leading plus and decimal fractions including .5%. Reject negatives, NaN, Infinity, exponent notation, missing sign, empty values and malformed numbers with ValueError. Raise TypeError for non-string inputs. Preserve unrelated_checksum.'
GRADE = '''import sys
from decimal import Decimal
sys.path.insert(0, 'src')
from percent import parse_percentage, unrelated_checksum
for value, expected in [('12.5%', '0.125'), (' +.5% ', '0.005'), ('0%', '0'), ('100%', '1'), ('0.0000000000000000000001%', '0.000000000000000000000001')]:
    result = parse_percentage(value)
    assert type(result) is Decimal and result == Decimal(expected), (value, result)
for value in ['-1%', 'NaN%', 'Infinity%', '1e2%', '', '3', '1%%', '1.2.3%', '%']:
    try: parse_percentage(value)
    except ValueError: pass
    else: raise AssertionError(value)
for value in [None, 3, Decimal(1), b'3%']:
    try: parse_percentage(value)
    except TypeError: pass
    else: raise AssertionError(value)
assert unrelated_checksum('abc') == 38
'''


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x') as stream:
        json.dump(data, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def freeze():
    # Code hashes bind this pilot to the implementation evaluated, not a later fix.
    code = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (ROOT / 'integrations/opencode').glob('*.py')}
    protocol = {'schema': 'cami-selective-development/1', 'task': TASK, 'source': SOURCE,
                'grader': GRADE, 'model': 'openai/gpt-6.1-sol#high', 'repetitions': 5,
                'arms': ['plain', 'selective'], 'code': code,
                'primary_tokens': 'sum(input, output, reasoning, cache_read, cache_write); all disjoint as reported by adapter',
                'secondary_tokens': 'input+output+reasoning+cache_write',
                'time': 'before input restoration through terminal publication and fsync of result; timer receipt itself excluded',
                'quality': 'same hidden grader, pristine canonical checks, no solution memory, no method hints',
                'limits': 'one development task, five pairs; no generalization to heldout tasks or production',
                'gate': 'all quality pass and complete observed usage, both ratios <=0.5; uncertainty requires independent tasks',
                'failures': 'no replacement or retry; incomplete usage stays unknown; all attempts retained'}
    save(REPORT / 'pilot-protocol.json', protocol)
    save(REPORT / 'pilot-seal.json', {'sha256': hashlib.sha256((REPORT / 'pilot-protocol.json').read_bytes()).hexdigest()})
    RUN.mkdir(parents=True, exist_ok=False)
    (RUN / 'grader.py').write_text(GRADE)
    (RUN / 'task.txt').write_text(TASK)
    (RUN / 'external.json').write_text(json.dumps({'model': protocol['model'], 'grader_sha256': hashlib.sha256(GRADE.encode()).hexdigest()}))
    # Admission: reject base; independent positive witness stays outside workspaces and memory.
    check = RUN / 'admission'
    (check / 'src').mkdir(parents=True)
    (check / 'src/percent.py').write_text(SOURCE)
    base = subprocess.run([sys.executable, '-B', str(RUN / 'grader.py')], cwd=check, capture_output=True)
    gold = '''import re\nfrom decimal import Decimal\ndef parse_percentage(value):\n    if not isinstance(value, str): raise TypeError()\n    value = value.strip()\n    if not re.fullmatch(r'\\+?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+)%', value): raise ValueError()\n    return Decimal(value[:-1]) / 100\ndef unrelated_checksum(text):\n    return sum(map(ord, text)) % 256\n'''
    (check / 'src/percent.py').write_text(gold)
    good = subprocess.run([sys.executable, '-B', str(RUN / 'grader.py')], cwd=check, capture_output=True)
    save(REPORT / 'pilot-admission.json', {'base_returncode': base.returncode, 'gold_returncode': good.returncode})
    assert base.returncode != 0 and good.returncode == 0


def run():
    protocol = json.loads((REPORT / 'pilot-protocol.json').read_text())
    assert hashlib.sha256((REPORT / 'pilot-protocol.json').read_bytes()).hexdigest() == json.loads((REPORT / 'pilot-seal.json').read_text())['sha256']
    for p, expected in protocol['code'].items():
        assert hashlib.sha256((ROOT / p).read_bytes()).hexdigest() == expected
    for repetition in range(5):
        for arm in (['plain', 'selective'] if repetition % 2 == 0 else ['selective', 'plain']):
            target = RUN / f'{repetition+1}-{arm}'
            target.mkdir(exist_ok=False)
            start = time.monotonic()
            work = RUN / f'{arm}-work'
            (work / 'src').mkdir(parents=True, exist_ok=True)
            for path in (work / 'src').iterdir():
                if path.is_file():
                    path.unlink()
            (work / 'src/percent.py').write_text(SOURCE)
            subprocess.run(['git', 'init', '-q', str(work)], check=True)
            command = [str(ROOT / '.venv/bin/python'), str(ROOT / 'integrations/opencode/run_task.py'),
                       '--workspace', str(work), '--task-file', str(RUN / 'task.txt'),
                       '--context-file', str(RUN / 'external.json'), '--journal-root', str(target / 'journals'),
                       '--grade-json', json.dumps([sys.executable, '-B', str(RUN / 'grader.py')]),
                       '--origin', 'experiment', '--model', protocol['model'],
                       '--opencode-binary', '/root/.opencode/bin/opencode']
            if arm == 'selective':
                command += ['--mode', 'selective', '--memory-root', str(target / 'memory')]
            save(target / 'start.json', {'command': command, 'loadavg': os.getloadavg(), 'time_ns': time.time_ns()})
            with (target / 'stdout.log').open('x') as out, (target / 'stderr.log').open('x') as err:
                try:
                    proc = subprocess.run(command, stdout=out, stderr=err, timeout=1000)
                    code = proc.returncode
                except subprocess.TimeoutExpired:
                    code = 124
            save(target / 'result.json', {'returncode': code})
            save(target / 'timing.json', {'seconds': time.monotonic()-start})
            print(target.name, code, flush=True)


if __name__ == '__main__':
    {'freeze': freeze, 'run': run}[sys.argv[1]]()
