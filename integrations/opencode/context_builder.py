"""Bounded source-only JSON bridge for the native OpenCode context hook."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import tiktoken

try:
    from . import selective_context as context
except ImportError:
    import selective_context as context

MAX_INPUT = 4 * 1024 * 1024


def _count_runtime():
    # Only the pinned proxy opts into reuse. Both operations run in fresh
    # interpreters, so identify the installed runtime on each invocation.
    if context.ENCODING.name != 'o200k_base' or getattr(tiktoken, '__version__', None) != '0.12.0':
        return None
    return context.digest(json.dumps([
        'cami-token-pairs/1', sys.executable, sys.version, tiktoken.__file__,
        tiktoken.__version__, context.ENCODING.name, 'disallowed_special=()',
    ]))


def handle(request):
    if not isinstance(request, dict):
        raise ValueError('JSON object required')
    operation = request.get('op', 'select')
    if operation == 'count':
        pairs = request.get('pairs')
        if not isinstance(pairs, list) or len(pairs) > 128:
            raise ValueError('bounded token pairs required')
        if any(not isinstance(p, dict) or not isinstance(p.get('before'), str)
               or not isinstance(p.get('after'), str) for p in pairs):
            raise ValueError('token pairs must contain strings')
        return {'schema': 'cami-token-pairs/1', 'tokenizer': context.ENCODING.name,
                'countRuntime': _count_runtime(),
                'counts': [{'before': context.count(p['before']), 'after': context.count(p['after'])}
                           for p in pairs]}
    if operation != 'select':
        raise ValueError('unsupported bridge operation')
    budget, incremental = request.get('budget', 1800), request.get('incremental', True)
    if type(budget) is not int or not 100 <= budget <= 8000 or type(incremental) is not bool:
        raise ValueError('invalid selector options')
    task = request.get('task')
    if not isinstance(task, str) or not task.strip() or len(task.encode()) > 65536:
        raise ValueError('bounded nonempty task text required')
    workspace, state = Path(request['workspace']).resolve(), Path(request['state']).resolve()
    if state.is_relative_to(workspace) or workspace.is_relative_to(state):
        raise ValueError('context state must be outside workspace')
    os.environ['XDG_STATE_HOME'] = str(state / 'index')
    selection = context.select_source(workspace, task, state, budget=budget, incremental=incremental)
    return {**selection, 'countRuntime': _count_runtime()}


def main():
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise ValueError('context bridge input too large')
    result = handle(json.loads(raw))
    sys.stdout.write(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    main()
