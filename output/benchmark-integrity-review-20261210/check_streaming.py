"""Independent post-run checks; never supplied to either benchmark agent."""
import itertools
import json
import random
import sys

sys.path.insert(0, '/candidate/src')
import requests

rng = random.Random(73112)
failures = []
checks = 0
for text_mode in (False, True):
    alphabet = ['a', 'b', '\r', '\n', ':', '\v']
    if text_mode:
        alphabet += ['λ', '\u2028', '\x85']
    payloads = [''.join(p) for n in range(4) for p in itertools.product(alphabet[:4], repeat=n)]
    payloads += [''.join(rng.choices(alphabet, k=rng.randrange(1, 24))) for _ in range(300)]
    for text in payloads:
        payload = text if text_mode else text.encode()
        for delimiter_text in (None, '::', 'aba'):
            delimiter = delimiter_text if text_mode or delimiter_text is None else delimiter_text.encode()
            if delimiter is None:
                expected = payload.splitlines(keepends=True)
            else:
                pieces = payload.split(delimiter)
                expected = [p + delimiter for p in pieces[:-1]]
                if pieces[-1]:
                    expected.append(pieces[-1])
            endings = ['\r\n', '\r', '\n'] + (['\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'] if text_mode else [])
            endings = endings if text_mode else [x.encode() for x in endings]
            sizes = []
            for record in expected:
                suffix = next((e for e in ([delimiter] if delimiter is not None else endings) if record.endswith(e)), None)
                sizes.append(len(record) - (len(suffix) if suffix is not None else 0))
            for chunks in ([payload], [payload[i:i + 1] for i in range(len(payload))]):
                for limit in (None, 1, 3):
                    response = requests.Response()
                    response.iter_content = lambda **kwargs: iter(chunks)
                    observed = []
                    error = None
                    try:
                        for item in response.iter_lines(keepends=True, delimiter=delimiter, max_line_length=limit):
                            observed.append(item)
                    except Exception as exc:
                        error = type(exc).__name__
                    first_bad = next((i for i, size in enumerate(sizes) if limit is not None and size > limit), len(expected))
                    wanted = expected[:first_bad]
                    wanted_error = 'ValueError' if first_bad < len(expected) else None
                    checks += 1
                    if observed != wanted or error != wanted_error:
                        failures.append(dict(payload=repr(payload), delimiter=repr(delimiter), chunks=repr(chunks), limit=limit,
                                             expected=repr(wanted), observed=repr(observed), expected_error=wanted_error, error=error))
print(json.dumps(dict(checks=checks, failures=len(failures), examples=failures[:10]), ensure_ascii=False))
