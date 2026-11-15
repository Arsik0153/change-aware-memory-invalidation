"""Generate an owned worker with a session-bound context profile, before prompt admission."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def build(target):
    source = (ROOT / 'scripts/opencode_benchmark/harness/container_worker.py').read_text()
    needle = '            prompt = request["prompt"]\n'
    insertion = '''            mode = os.environ['CAMI_NATIVE_MODE']
            profiles = Path(os.environ['CAMI_CONTEXT_PROFILES'])
            profiles.mkdir(parents=True, exist_ok=True)
            profile = {'schema': 'cami-native-context/1', 'sessionID': session['id'],
                'activation': __import__('uuid').uuid4().hex, 'workspace': '/workspace',
                'state': '/state/cami-context', 'task': prompt, 'budget': 1800,
                'mode': mode, 'model': 'openai/gpt-6.1-sol#high',
                'auditFile': '/state/evidence/context-projection.jsonl'}
            write(profiles / (session['id'] + '.json'), profile)
'''
    assert source.count(needle) == 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source.replace(needle, needle + insertion))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    build(parser.parse_args().target)
