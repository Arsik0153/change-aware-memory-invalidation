"""Authored development cases. These are not heldout or production traffic."""

FILES = {
    'README.md': 'Dispatch is a small job client. Configuration is in dispatch/config.py.\nRun checks with python -m unittest discover -s tests.\n',
    'dispatch/__init__.py': '',
    'dispatch/config.py': '''DEFAULT_TIMEOUT_MS = 3000

def timeout_ms(options):
    value = options.get("timeout_ms")
    return DEFAULT_TIMEOUT_MS if value is None else value
''',
    'dispatch/client.py': '''from .config import timeout_ms

def request_options(options):
    return {"timeout_ms": timeout_ms(options), "retries": options.get("retries", 2)}

def endpoint(base, path):
    return base.rstrip("/") + "/" + path.lstrip("/")
''',
    'dispatch/batch.py': '''from .client import request_options

def batch_options(options):
    merged = dict(options)
    merged.setdefault("timeout_ms", 1500)
    return request_options(merged)
''',
    'dispatch/retry.py': '''def delays(attempts, base, cap):
    """Return one delay per retry, capped at cap."""
    return [max(cap, base * (2 ** index)) for index in range(attempts)]
''',
    'dispatch/headers.py': '''def authorization_headers(token, extra=None):
    result = dict(extra or {})
    result["Authorization"] = "Bearer " + token
    return result
''',
    'dispatch/redact.py': '''SENSITIVE = {"authorization", "x-api-key"}

def safe_headers(headers):
    return {name: "[redacted]" if name in SENSITIVE else value
            for name, value in headers.items()}
''',
    'dispatch/logging.py': '''from .redact import safe_headers

def event_record(url, headers):
    return {"url": url, "headers": safe_headers(headers)}
''',
    'tests/test_client.py': '''import unittest
from dispatch.client import request_options

class ClientTest(unittest.TestCase):
    def test_explicit_timeout(self):
        self.assertEqual(request_options({"timeout_ms": 600})["timeout_ms"], 600)
''',
    'tests/test_retry.py': '''import unittest
from dispatch.retry import delays

class RetryTest(unittest.TestCase):
    def test_count(self):
        self.assertEqual(len(delays(3, 1, 8)), 3)
''',
    'docs/options.md': 'timeout_ms is a nonnegative millisecond count. Explicit zero means no wait.\nHeader names preserve their original spelling in logs.\n',
}

CASES = [
    {'id': 'navigate', 'turns': [{'prompt': 'Find where the ordinary request and batch request obtain their default timeout. Read the relevant code and reply exactly: request=<milliseconds>;batch=<milliseconds>. Do not change files.'}], 'grade': 'navigate'},
    {'id': 'bounded-retry', 'turns': [{'prompt': 'Fix dispatch retry scheduling: delays must be exponential from base and never exceed cap. Preserve the existing API and return one delay per retry. Check the behavior with zero retries and with a cap below base.'}], 'grade': 'bounded-retry'},
    {'id': 'header-redaction', 'turns': [{'prompt': 'Fix header logging so sensitive header names are recognized case-insensitively while preserving original keys and ordinary values. Cover Authorization and X-API-Key through the event_record entry point. Keep the existing APIs.'}], 'grade': 'header-redaction'},
    {'id': 'dirty-followup', 'turns': [
        {'prompt': 'Read how request_options selects its default timeout, and reply exactly default=<milliseconds>. Do not edit files.'},
        {'replace': {'dispatch/config.py': FILES['dispatch/config.py'].replace('3000', '4200')},
         'prompt': 'The timeout configuration has just been updated outside this session. Add a keyword-only timeout_scale=1 argument to request_options and batch_options. Multiply the resolved timeout by that scale, including ordinary defaults, the batch default, explicit values and zero. Preserve existing calls and avoid mutating caller options. Read the current source before editing; reply with a short description when done.'},
    ], 'grade': 'dirty-followup'},
]


def case_by_id(identifier):
    return next(case for case in CASES if case['id'] == identifier)
