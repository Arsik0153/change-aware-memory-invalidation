# Reproduce selective-context checks

Use Python 3.12 and install this branch with its pinned dependencies. Run commands
from the repository root. The Git base is `feature/cami-v2-task-memory` at `918ec0a`.

```sh
.venv/bin/pytest tests/test_selective_context.py tests/test_selective_audit.py \
  tests/test_task_v2.py tests/test_task_session.py -q
.venv/bin/pytest -q -m 'not docker'
.venv/bin/ruff check integrations/opencode scripts/selective_context \
  tests/test_selective_context.py tests/test_selective_audit.py
.venv/bin/mypy src/cami
```

Mypy covers the existing typed source package; dynamically typed integration
modules are checked by contract tests, Ruff and installed-wheel execution.

Rebuild the cost audit from the preserved raw journals:

```sh
.venv/bin/python scripts/selective_context/audit_journals.py \
  /path/to/extracted/pilot-root /tmp/pilot-audit.json
.venv/bin/python scripts/selective_context/summarize_pilot.py
```

`summarize_pilot.py` expects raw runs at `runs/selective-context-pilot` and verifies
the frozen protocol seal and original input/task before aggregating all ten rows.
Its chart is a standalone HTML artifact. The separate inline chart uses the same
ratios. Failed/incomplete rows remain present; missing usage does not become zero.

The live driver refuses to overwrite existing attempts. To conduct a *new*
experiment, copy `pilot.py` and give `RUN` and `REPORT` fresh absolute directories.
Never replace these historical reports. Then run the copied driver's `freeze`
and `run` commands. The measured candidate is the evaluated wheel; the final wheel
contains the documented input-boundary fix. Live models can return different code,
tool calls and usage on a subsequent experiment.

```sh
uv build --wheel --out-dir /tmp/cami-selective-wheel
uv venv /tmp/cami-selective-installed --python .venv/bin/python
uv pip install --python /tmp/cami-selective-installed/bin/python \
  /tmp/cami-selective-wheel/cami-0.1.0-py3-none-any.whl
/tmp/cami-selective-installed/bin/python -m cami.opencode.run_task --help
```

Installed retrieval must use a Git repository root. State/output must be outside
the target repository. `installed-first-check.json` preserves the first invalid
fixture; `installed-final-check.json` verifies the final installed module digest,
subprocess invocation and bounded source packet on a valid Git root.

`local_ablation.py` requires the existing development Click clone at
`data/corpora/click`, refuses to overwrite `runs/selective-local-ablation`, and
writes a separate untimed cProfile. Its payload results are not agent performance
results. All historical snapshots and output definitions remain unchanged.
