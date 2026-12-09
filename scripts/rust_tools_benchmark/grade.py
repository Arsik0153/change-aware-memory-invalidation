"""Trusted development checks, mounted only after the model container stops."""
import json
from pathlib import Path
import sys


def grade(identifier, workspace, answers):
    sys.path.insert(0, str(workspace))
    if identifier == 'navigate':
        assert answers[-1].strip() == 'request=3000;batch=1500'
    elif identifier == 'bounded-retry':
        from dispatch.retry import delays
        assert delays(0, 2, 8) == []
        assert delays(5, 2, 8) == [2, 4, 8, 8, 8]
        assert delays(3, 9, 3) == [3, 3, 3]
        assert delays(3, 0, 8) == [0, 0, 0]
    elif identifier == 'header-redaction':
        from dispatch.logging import event_record
        headers = {'Authorization': 'secret', 'aUtHoRiZaTiOn': 's2', 'X-API-Key': 's3', 'Accept': 'application/json'}
        original = dict(headers)
        assert event_record('/jobs', headers) == {'url': '/jobs', 'headers': {**headers, 'Authorization': '[redacted]', 'aUtHoRiZaTiOn': '[redacted]', 'X-API-Key': '[redacted]'}}
        assert headers == original
    elif identifier == 'dirty-followup':
        assert answers[0].strip() == 'default=3000'
        from dispatch.client import request_options
        from dispatch.batch import batch_options
        for function, default in [(request_options, 4200), (batch_options, 1500)]:
            assert function({})['timeout_ms'] == default
            assert function({}, timeout_scale=2)['timeout_ms'] == default * 2
            for value in (0, 17):
                options = {'timeout_ms': value, 'retries': 4}
                assert function(options, timeout_scale=3) == {'timeout_ms': value * 3, 'retries': 4}
                assert options == {'timeout_ms': value, 'retries': 4}
    else:
        raise ValueError('unknown case')


if __name__ == '__main__':
    try:
        grade(sys.argv[1], Path('/workspace'), json.loads(Path('/answers.json').read_text()))
    except Exception as error:
        print(json.dumps({'quality': False, 'error_type': type(error).__name__, 'error': str(error)}))
        raise SystemExit(1)
    print(json.dumps({'quality': True}))
