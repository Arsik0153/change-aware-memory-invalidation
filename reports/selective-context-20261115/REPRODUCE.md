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

## Native request-boundary study

The current implementation commit is `1d8dbbe`; the measured wheel is
`wheels/native-hook-v10/cami-0.1.0-py3-none-any.whl`. Its SHA and immutable native
image ID are recorded in `isolated/native-runtime-v10.json`. The grader image is
separate. Python 3.12.3 is deliberate: a later urllib behavior change breaks an
unrelated historical Packaging check. All 30 canonical base/gold admissions use
the grader image recorded in `isolated/docker-admission-v4.json`.

```sh
node --test tests/context_projection.test.mjs tests/context_plugin.test.mjs
.venv/bin/pytest tests/test_selective_context.py tests/test_selective_audit.py \
  tests/test_task_v2.py tests/test_task_session.py \
  tests/test_opencode_task_entrypoint.py tests/test_task_recovery.py -q
.venv/bin/ruff check integrations/opencode scripts/selective_context/isolation \
  tests/test_selective_context.py tests/test_opencode_task_entrypoint.py
```

The preserved `native-v9-focused.log` contains the executed 64-test focused set;
`native-v11-node.log` contains 44 JS tests. The broad 1839-test result predates the
native hook. These are different validation scopes, not additive test totals.

Build the same image family using the saved wheel, pinned base and Dockerfiles:

```sh
cp reports/selective-context-20261115/wheels/native-hook-v10/cami-0.1.0-py3-none-any.whl \
  runs/selective-isolated/runtime/cami-0.1.0-py3-none-any.whl
docker build --pull=false -t cami-selective-native-v10:20261115 \
  -f scripts/selective_context/isolation/Dockerfile.native runs/selective-isolated/runtime
docker build --pull=false --build-arg NATIVE_IMAGE=cami-selective-native-v10:20261115 \
  -t cami-selective-native-v10-py3123:20261115 \
  -f scripts/selective_context/isolation/Dockerfile.python3123 runs/selective-isolated/runtime
```

Exported image IDs and wheels are retained. Disposable build caches can be
reclaimed with `reclaim_owned_build_cache.py`, which selects only descendants of
this study's uniquely identified native-wheel COPY records, uses explicit cache
ID filters and verifies that every exported image ID remains present. It never
prunes arbitrary host resources.

The published protocol and seal are immutable. Each phase archives the controller
sources, including the generated worker, before paid calls. A study refuses a
changed source hash or runtime identity. Existing attempts are never overwritten
or automatically retried. For a new experiment use new run/report destinations;
do not rerun `freeze` over these historical paths. Preserve every failed attempt.

Analysis can be regenerated without model calls:

```sh
.venv/bin/python scripts/selective_context/isolation/analyze.py --phase development-v2
.venv/bin/python scripts/selective_context/isolation/analyze.py --phase final
.venv/bin/python scripts/selective_context/isolation/warm_study.py analyze
.venv/bin/python scripts/selective_context/isolation/audit_native.py --phase final
.venv/bin/python scripts/selective_context/isolation/accounting.py
.venv/bin/python scripts/selective_context/isolation/render_results.py
```

`finish_studies.py` implements the predeclared ordering: finish development, select
by its sealed rule, freeze final, run final, then run the separately frozen warm
study. It never overlaps model trials or substitutes gold repairs between warm
turns. A partial attempt or unproven owned-container removal requires explicit
investigation before continuation.

The native hook proof uses the real pinned binary, a local synthetic Responses
SSE provider and no real credentials/network. `run_composition.py --out NEW_PATH`
runs it in a fresh offline container; `--warm` also proves three fresh idle fences,
complete audit coverage and three source checkpoints in one real native session.
Early warm proof fixture failures (missing audit directory, then Git ownership)
are retained. Those failures involved zero real model calls; the corrected v4
fixture matches the lifecycle's actual UID ownership.

Real-provider controls remain separate from task measurements. The first explicit
`truncation=disabled` request was rejected; later controls omit that unsupported
parameter. A short task succeeds, while 12 authored historical user/assistant
pairs containing approximately 1.2 million repeated filler tokens plus the final
short input produce `context_length_exceeded`. The controls establish the pinned
endpoint behavior, not future provider guarantees. Missing failed-request usage
stays unknown. `runtime-admission.json` pins the control evidence SHA values and
qualifies the earlier endpoint-control image versus the final v10 composition image.

The primary estimator averages five runs within each task, then takes the median
of candidate/plain task ratios. Its interval resamples tasks, not individual
runs. Full native tokens include cache read. `token_work` is secondary and cannot
replace that denominator. Cold tasks and the authored warm sequence have separate
results; warm ranges do not pretend that three dependent features are independent
tasks. A first named patch/edit/write is a navigation proxy, not proof of the first
useful edit. Source-only canonical grading remains the quality criterion.

Before any paid warm session, an additional publication-boundary check found that
`.py` checkpoint artifacts were rejected by the existing fail-closed exporter.
The original pre-model warm seal remains in `isolated/warm-pre-model-publication`.
The corrected worker writes `.source.txt`, and the controller verifies each
exported source SHA against its turn receipt before counting success. The v5
synthetic native proof passes. `prove_publication.py` separately executes the real
owned no-model lifecycle and proves that source bytes survive export unchanged;
its old-format rejection control is `isolated/warm-publication-before.json`.
No paid warm attempts were discarded or replaced. The primary 30-task runtime and
controller seal stayed intact throughout this pre-model warm preparation fix.

The original final controller stopped after 50 real model sessions at a missing
`input_hashes` field, before any model call/container/workspace for slot
`06-1-incremental`. Two records lacked that inventory and two lacked a metadata
SHA. The admission-history writer had published a record before completing its
guards; an additional boundary regression test now rejects both omissions before
sealing. Seven contract/recovery tests pass; the two before-fix failures are kept.

`isolated/final/controller-amendment.json` and its seal preserve the original
protocol bytes. The amendment only fills missing guard fields from the original
frozen Git commits and verifies all 30 base/gold trees and task semantics. It pins
the amended controller and maintenance source hashes. The native wheel/image,
algorithm, prompts, task IDs/order, model, tools, tests and thresholds are unchanged.
The original zero-model failure remains under
`runs/selective-isolated/final/pre-admission-failures/06-1-incremental`. No completed
model run is repeated. Only that unadmitted slot restarts with fresh state.

Primary analysis counts the failure as a quality/operational failure, separately
shows the resumed model's canonical quality, and adds the entire interruption
span to that slot's full time. The strict original success gate therefore remains
unqualified by this failure; it cannot be turned green by recovery. All observed
model tokens are still counted once. This explicit amendment is a material
limitation, not a silent replacement or an unchanged-protocol claim.

An additional offline control exercises the ordinary installed task entrypoint,
including its durable journal and grader, against an owned managed `serve
--service` instance and an authored Responses SSE provider. Service mode stores its
admin password in the configured state directory; the fixture discovers that own
service and copies only its ephemeral control password into the isolated client
home. It never reads the user's credentials or permits network egress.

The configuration premise probe confirms that the JSON configuration was read;
the plugin registry was empty before the agent catalog was initialized. The cold
v10 CLI failed before model admission. The candidate caller explicitly initializes
the agent catalog and uses the API's `location[directory]` query. The same cold
control then passes with two authored requests, full hook audits and terminal
usage, successful source-preservation grading, and no replay/solution-cache write.
`composition-task-cli-v6-cold-before` and `v7-cold-after` preserve both controls.
The latter mounts only the candidate caller module into the pinned v10 image.
The final `composition-task-cli-v8-installed-delivery` control installs delivery
v11 and passes the same cold check without any caller overlay. Selector, projection plugin,
worker, model settings and measured v10 images remain unchanged. The benchmark
lifecycle already performs this catalog initialization, so its source-only model
context did not change with this caller repair.

## Completed delivery

All sealed studies are complete: 40 development attempts, 300 independent final
attempts, and 20 warm sessions with three turns each. The final result is negative:
the selected incremental arm's median time ratio is 1.143259 and all-token ratio
1.005099. Do not restart the immutable attempts to obtain a different result.
Read `README.md`, `isolated/final/results.json`, `isolated/warm/results.json` and
`isolated/all-attempt-accounting.json` for uncertainty, failures and cost limits.

The delivery wheel is `wheels/delivery-v11/cami-0.1.0-py3-none-any.whl`.
`isolated/delivery-v11.json` records its SHA, its installed image ID and a bytewise
wheel comparison: only `cami/opencode/run_task.py` and RECORD differ from v10.
Do not describe the entire v11 package as the measured artifact.

```sh
docker image inspect --format '{{.Id}}' cami-selective-native-v10-py3123:20261115
# Require sha256:d581535e38e6c52e2b5a73daac9e69662577513c72a609d0106398c3436dd92e.
docker build --pull=false -t cami-selective-delivery-v11:20261116 \
  -f scripts/selective_context/isolation/Dockerfile.delivery \
  reports/selective-context-20261115/wheels/delivery-v11
```

The complete offline proof command is preserved in
`runs/selective-isolated/composition-task-cli-v8-installed-delivery/command.json`.
For another proof create a new writable output directory, replace only the
`/proof` source mount with that fresh directory, and execute the JSON argv as an
argument list. It uses the pinned binary and installed image, network none, UID
65534, dropped capabilities, an owned ephemeral managed service, and an authored
provider. It reads no real credentials and performs no real model calls.

Own proxy/network cleanup was verified in `isolated/owned-resource-cleanup.json`.
No other containers, networks or images were pruned. Image IDs are retained on
the original host; Docker images and the external OpenCode binary are not embedded
in the evidence archive. The archive includes wheels, source, Dockerfiles, fixture
trees, frozen controllers, published per-request evidence, quality reports and
all interrupted attempts. Symlinks are neither followed nor archived; private
state and credential stores are excluded. `isolated/evidence-files.json` lists
regular archived files with SHA256; `isolated/delivery-archive.json` records the
outer archive SHA256. Rebuild an archive only to a fresh filename:

```sh
.venv/bin/python scripts/selective_context/isolation/package_evidence.py \
  --out output/cami-selective-context-NEW.tar.gz
```

The static PNG/SVG/PDF plots use the same sealed estimators as the report. The
inline HTML was displayed through `html_render`; the headless preview exited
with code 1, so browser screenshot validation is not claimed. The exported PNG
was inspected directly.
