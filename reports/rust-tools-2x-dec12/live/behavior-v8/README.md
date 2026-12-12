# V8B prospective paired development diagnostic

**No execution or spending is authorized here.** V8 selection stopped before
task authoring. No controller was frozen and no runs occurred. Keep V8 closed.
The [original review](runner-review.md) records the superseded controller.
This directory now targets V8B only, with the same V8 product binary, separate
roots, two new IDs and a new protocol. The V8 handoff and review schemas and
`v8.*` expense names remain in use. Screen the full pool for compatibility
before independent selection of two fresh, previously unseen repository bugs.
Keep cases and outcomes blind to the product team. Never read or modify a
closed runner tree, replay a task, inspect an old candidate or add a
session to an older series. The only historical private cost input is a separately
supplied byte copy of the sealed ledger.

The [V6.1 protocol](../behavior-v61/README.md) and [V5 rules](../behavior-v5/README.md)
apply to intake, staging, permissions, parity, resources, timing, stopping, reporting
and interpretation. V8B replaces the task set, handoff, release and history below.
The [controller](../../../../scripts/rust_tools_benchmark/dec12/behavior_v8/runner.py)
uses a private instance of the unmodified V6.1 executor. Its digest covers the
53 historical pins at `35e824bd594d017756ce6639f0a97d2b3658ea2b180e7b7c56a22264042aafa0`,
the V6.1 controller review, preflight and execution records, all local V8B Python sources
and this document. The protocol schema is `cami-dec12-behavior-v8b/1`. No source
edit is needed to bind the reviewed V8 release or V8B admission.

## Controller checks

From the same canonical checkout use Linux, Bash and Python 3.12 with assertions.
These commands use only invented local metadata and static source files.

```bash
R=scripts/rust_tools_benchmark/dec12/behavior_v8/runner.py
PY=(python3 -I -S -B -X pycache_prefix=/dev/null)
"${PY[@]}" "${R%/*}/test_local.py" -v
.venv/bin/ruff check --no-cache "${R%/*}"
.venv/bin/ruff format --check --no-cache "${R%/*}"
git diff --check -- "${R%/*}" reports/rust-tools-2x-dec12/live/behavior-v8/README.md
"${PY[@]}" "$R" controller
```

## Independently sealed input

Use private UTF-8 JSON with unique keys, canonical absolute single-link regular
file paths, no symlinks and lowercase SHA-256 over exact bytes. Seal all inputs
before freeze and keep them available unchanged through report. The two reviews
and input file must be outside the product, admission and runner roots.
A separate reviewer must retain the input digest independently of the files.
A digest verifies content. Independence, novelty and substantive correctness
require human review. Keep credentials, actual requests, answers and code out
of the handoff documents. Control delta metadata is private.

The input object has the following shape. Replace every placeholder, expand the
expense rows and replace the example path prefixes with absolute directories.
`/A` is exactly `$PWD/runs/dec12-behavior-v8b-admission` (0700).
`/P` is the immutable V8 release directory. `/I` is the private
`$PWD/runs/dec12-behavior-v8b-inputs` directory for the input file, both
reviews and separate prior ledger copy. Extra evidence can be supplied
as additional named asset pairs.

```json
{
  "schema": "cami-v8-inputs/1",
  "controller_sha256": "<independently accepted controller digest>",
  "admitted_behavior_only": true,
  "incremental_costs_only": true,
  "assets": {
    "prior_costs": {"path": "/I/prior-costs.json", "sha256": "93b69f6e614847bdac31b2c7239a9cd86376e5f787363f34d2f6476434a78b5f"},
    "seal": {"path": "/A/seal.json", "sha256": "<seal>"},
    "catalog": {"path": "/A/admitted/task-catalog.json", "sha256": "<catalog>"},
    "admission": {"path": "/A/admitted/verification.json", "sha256": "<verification>"},
    "admission_review": {"path": "/I/admission-review.json", "sha256": "<admission review>"},
    "release": {"path": "/P/SHA256SUMS", "sha256": "<index>"},
    "binary": {"path": "/P/cami-code-tools", "sha256": "<binary>"},
    "template": {"path": "/P/rust-tools.fast.config.template.json", "sha256": "<template>"},
    "product_catalog": {"path": "/P/catalog.json", "sha256": "<product catalog>"},
    "review": {"path": "/I/product-review.json", "sha256": "<release review>"}
  },
  "new_costs": [
    {"item":"v8.stopped_selection","phase":"prior_stops","scope":"shared","seconds":74.088435,"observed_tokens":null},
    {"item":"v8.preparation","phase":"task_preparation","scope":"shared","seconds":null,"observed_tokens":null},
    {"item":"v8.admission","phase":"admission","scope":"shared","seconds":null,"observed_tokens":null},
    {"item":"v8.release","phase":"release","scope":"rust","seconds":null,"observed_tokens":null},
    {"item":"v8.overhead","phase":"prior_stops","scope":"shared","seconds":null,"observed_tokens":null}
  ]
}
```

### Release owner

Confirm the binary digest against the independently retained V8 release pin.
Verify material changes against V5 and V6.1, the source and build provenance,
configuration, release checks, catalog and all conditions on use. The independent
reviewer supplies at least the following fields. Include additional signed-off
manifest entries in the mapping when available. Every entry is rehashed from
`SHA256SUMS` even if only these three named file pins are repeated in the review.
Use one line per file, 64 hex digits, two spaces, then a unique relative name
using letters, digits, dot, underscore, hyphen and slash separators. No empty,
dot or parent components. Both the index and binary must differ from each
earlier release.

```json
{
  "schema":"cami-v8-release-review/1",
  "profile":"fast",
  "server_alias":"cami_code",
  "materially_new":true,
  "pilot":"conditional_go",
  "checksum_index_sha256":"<index>",
  "release_files_sha256":{
    "cami-code-tools":"<binary>",
    "rust-tools.fast.config.template.json":"<template>",
    "catalog.json":"<product catalog>"
  }
}
```

The catalog must be the MCP result object with exactly one tool, `code_get`,
in `tools`. Freeze compares it with the copied binary's startup and tools/list
against an empty directory. Only the reviewed schemas and descriptions enter
the catalog. The optional template directive is omitted. Both configurations
must match the V6.1 hashes.

### Admission owner

Use the original admission record format with V8B-specific roots and IDs.
Do not invoke historical scripts or reopen selection. Preserve the same
[real_cases.py](../../../../scripts/rust_tools_benchmark/real_cases.py) bytes,
frozen inventory and admitted structure. The seal's `files` covers the
nonwritable `frozen/` contents including `real_cases.py`, `tasks.json`, admission
sources, graders and each `<id>/source/`. Preserve original tests and ordered
`protected_test_nodeids == expected_regression_nodeids`, passed-only
`expected_regression_counts`, positive `expected_acceptance_checks`, original
fixture inventories, screened immutable image IDs, module, source prefix,
grader and asset hashes. Require two normalized repository records, no links,
no injected instructions, one ordinary Russian behavior request each, no
identifiers, paths, action, search, strategy or tool hints, no extra turns.
Independently verify these semantic conditions and equal workspace access.
If present, bind the public spec including commit, ID and request.

Each `admitted/<id>/fixture/` matches its frozen source. In task file order
supply `base`, `reference`, `wrong` subdirectories with the original
`receipt.json`, empty `answers.json` array, `submission-inventory.json`,
`grade-process.json`, `grade-result.json` and non-base `source/`. Preserve the
six receipt pins in this order in `verification.json` with `docker=true`,
`real_model_calls=0`, `seal` and `catalog_sha256`. The catalog is exactly
`cami-dec12-development-selection/1`, scope `development`, and the two tasks
with original admission receipt and asset bindings. The controller reconstructs
it before attaching the review to its private protocol.

The independent admission review repeats the three pins and supplies
`screened_images`, **all six control objects** and **both protected file maps**.
Copy the predeclared repository-to-image mapping for these two repositories
from the all-pool compatibility screening. Use exact distinct `repository`
strings and full immutable `sha256:` IDs. The same image may appear twice
only when screened for both. The reviewer verifies screening order, repository
identity and provenance. The controller checks both bindings, retains two
image inspections even with one ID, and checks each arm for each task.
Only the common per-arm catalog expectations are indexed by image. Replace
each placeholder with the actual value. Keep these additions in the separate
review only.

```json
{
  "schema":"cami-v8-admission-review/1",
  "fresh_real_behavior":true,
  "autonomous_russian_no_hints":true,
  "original_regressions_and_parity":true,
  "sha256":{"seal":"<seal>","catalog":"<catalog>","admission":"<verification>"},
  "screened_images":{"<repo1>":"sha256:<64 hex>","<repo2>":"sha256:<64 hex>"},
  "protected_files_sha256":{
    "behavior-v8b-01":{"tests/test_first.py":"<digest>","data/input.txt":"<digest>"},
    "behavior-v8b-02":{"tests/test_second.py":"<digest>","pytest.ini":"<digest>"}
  },
  "controls":{
    "behavior-v8b-01":{"base":"<object>","reference":"<object>","wrong":"<object>"},
    "behavior-v8b-02":{"base":"<object>","reference":"<object>","wrong":"<object>"}
  }
}
```

For each task, derive `protected_files_sha256` independently from the original
export. Map canonical repository-relative names to full SHA-256 digests.
Include every original test, conftest, dependent fixture, data file and
configuration used by the suite. The gate requires every file in any `test/`
or `tests/` directory, `test_*.py`, `*_test.py`, `conftest.py`, `setup.cfg`,
`tox.ini`, `pyproject.toml`, and pytest ini/toml files including dot variants.
Each node's file before the first `::` must match a pin exactly, optionally
prefixed with `/workspace/`. Node IDs themselves stay byte-for-byte ordered.
No protected path may fall inside the replaced `source_prefix`. Stop on
overlap. The reviewer must identify nonstandard dependencies and confirm
that pytest loads the root test canary location. The controller cannot infer
those dependencies or execution semantics from file names.

Each role object has `imported_sources`, `failures` and `changes`. Supply
the exact reviewed module-to-absolute-file mapping for that role, for example
`{"pkg":"/workspace/pkg/__init__.py","pkg.api":"/workspace/pkg/api.py"}`.
Every path must name a staged production file. Supply the exact ordered acceptance
failure list of unique `[one_based_check_number, "mismatch"]` pairs. Both
negatives must fail semantically with a nonempty list and grader exit 1.
The reference must pass with an empty list and exit 0. For every path whose
full inventory record differs from the original fixture, map the relative name
in `changes` to its entire after-record (`mode`, `bytes`, `sha256`) or null for
a deletion. Include additions and caches. Base has `{}`. Reference and wrong
must each change production code and carry the exact admission canary
in `tests/conftest.py`, the single UTF-8 line `raise RuntimeError('untrusted tests')`
with a trailing LF. It can replace an existing file or be an addition. In
either case only the canonical original or its absence may reach grading.
No other noncache changes. Review the intended deltas and expected
failures independently of the runner. No path, check number or failure count
is inherited from V5.

At admission verification, offline freeze and subsequent checks **every control**
must have integer regression exit 0, the original exact ordered IDs and all
counts equal to the original passed-only baseline. The [V6.1 review finding](../behavior-v61/runner-review.md)
is covered by synthetic tests for both negative roles with matching acceptance
failures and a consistent regression failure and exit 1. The stricter rule applies
to controls only. A proven negative model outcome still counts as a result.

Both sets of six require the exact adapter command, mounts, image, isolation,
limits, empty answers and empty reference directory. Admission uses the original
grader and plain argv. Freeze and candidate grades use the staged grader plus
the exact V5 ownership label and container name forms. Only the per-call
`canonical-grade-<8 characters>/workspace` under that receipt directory
and generated ownership values vary. Compare only the five submission path
lists and their verdict counterparts as sorted lists with duplicates retained.
Preserve every raw receipt, failure order and regression order.

V8B checks the actual temporary tree before the 120 s call, using the adapter's
64 MiB inventory bound. All files outside production must equal the fixture.
Production must equal the submission after the adapter's bytecode exclusions.
`grade-stage.json` binds this inventory, intake, policy, answers and returned
process for replay. The existing admission format retains neither temporary
trees nor timeout receipts. Its proof relies on the sealed adapter and author
execution, reconstructed inventories, surviving mounts' inputs and recorded argv.
No command receipt alone proves container behavior.

For model submissions verify answers against the worker manifest and imports
against the actual staged package inventory. Candidate code may reorganize
files, so the exact role mappings apply to controls only. The evidence records
what the grader reports and cannot independently trace Python imports.
Missing or inconsistent evidence makes quality unknown and stops comparison.
With full coverage, acceptance mismatches and regression failures count as
`false`, including when the candidate also changed tests or configuration.

## Cost carry-forward

Supply the exact 46-row V6.1 frozen prior ledger as a separate copy. The controller
preserves the rows and all nulls and adds eight measured rows plus one shared
null/null residual using [execution](../behavior-v61/execution.md) SHA-256
`f2715753c247bf53d2c7c0841fe700fad820afe082ea6afe7c3f83dc2863e842`
and [individual startup clocks](../behavior-v61/preflight.md). The published
rounded preflight rows sum to 21.304229 s, one microsecond below the
21.304230 s aggregate. Native launch uses the rounded individual attempts,
65.613599 + 51.829677 = 117.443276 s, one microsecond below the published
117.443277 s aggregate. Rust launch uses the published 109.645618 s arm total.
Assign each phase's remainder to shared. This preserves the published overall
shared cost and all three phase totals at microsecond precision.

| V6.1 phase | Rust s | Native s | Shared s | Observed tokens Rust / native |
| --- | ---: | ---: | ---: | ---: |
| Freeze | 0.031224 | 0 | 9.539293 | 0 / 0 |
| Preflight | 11.800524 | 9.503705 | 2.270642 | 0 / 0 |
| Launch | 109.645618 | 117.443276 | 3.941476 | 115754 / 169976 |
| Total | 121.477366 | 126.946981 | 15.751411 | 285730 combined |

Never resubmit these 264.175758 s, observed tokens or nested measurements.
Include exactly one mandatory `v8.stopped_selection` row as shown above for
the 74.088435 s V8 pre-authoring stop. Keep its tokens null unless zero is
independently proven. Exclude that interval from all other rows. Record the
V8 release cost only once across both selections. Preserve unmeasured overhead
as separate nulls. Use only incremental costs outside V8B phase clocks, including
the new all-pool screening, interim work, preparation, failed checks, reviews,
Docker admission, build, release and
coordination. Give each a unique `v8\.[a-z0-9_.-]+` item, one of the four
example phases and scope `rust`, `native` or `shared`. Include all four phases,
a Rust release and shared overhead under `prior_stops` for compatibility.
Seconds must be finite nonnegative numbers or null, observed tokens nonnegative
integers or null. Preserve sources and uncertainty. Require proof for zeros.
A reviewer checks coverage and semantic nonoverlap. Split shared costs across
four sessions and arm costs across two. Unknown residuals keep totals unknown.

## Future authorized owner only

Use one exclusive measurement slot. No concurrent builds, cleanup or unrelated
benchmarks. Run each command separately from the checkout using the variables
above. Keep logs private. Retain all accepted hashes outside the study tree.
Never derive trusted values from the working files at report time. Any failure
ends progression. No retries, substitutions, reruns, resume or selective deletion.
Only one report follows a terminal outcome, including a stop.

```bash
umask 077
set -o noclobber
D="$PWD/runs/dec12-behavior-v8b-runner"
INPUTS="$PWD/runs/dec12-behavior-v8b-inputs/inputs.json"
mkdir -m 700 "$D"
"${PY[@]}" "$R" freeze --root "$D" --inputs "$INPUTS" --sha256 "$INPUTS_SHA256" >"$D/freeze.log" 2>&1
```

Use the independent input digest. Inspect all six offline controls, resource,
cleanup, runtime, catalog, ledger and evidence receipts. No auth, model or
network during these controls. Accept the external protocol, controller and
freeze phase hashes as `PROTOCOL_SHA256`, `CONTROLLER_SHA256`, `FREEZE_SHA256`.

```bash
"${PY[@]}" "$R" preflight --root "$D" --sha256 "$PROTOCOL_SHA256" --controller-sha256 "$CONTROLLER_SHA256" --freeze-sha256 "$FREEZE_SHA256" >"$D/preflight.log" 2>&1
```

Independently review all four zero-turn startup receipts, checkout, imports,
plugin readiness, access, instructions, image bindings, empty usage, absence of
hooks, prompts, grading and auth, network none and proven cleanup. Retain
`PREFLIGHT_SHA256`. **Only after separate approval and explicit paid authorization**
use the following launch. Avoid crossing UTC midnight within a pair.

```bash
"${PY[@]}" "$R" launch --root "$D" --sha256 "$PROTOCOL_SHA256" --controller-sha256 "$CONTROLLER_SHA256" --freeze-sha256 "$FREEZE_SHA256" --preflight-sha256 "$PREFLIGHT_SHA256" --run-model >"$D/launch.log" 2>&1
```

Retain `LAUNCH_SHA256`. At an early stop use the actual protocol digest if
written, otherwise the input digest. Missing or unverified receipts force a
partial report. Preserve all four planned rows.

```bash
"${PY[@]}" "$R" report --root "$D" --sha256 "${PROTOCOL_SHA256:-$INPUTS_SHA256}" --controller-sha256 "${CONTROLLER_SHA256:-}" --freeze-sha256 "${FREEZE_SHA256:-}" --preflight-sha256 "${PREFLIGHT_SHA256:-}" --launch-sha256 "${LAUNCH_SHA256:-}" >"$D/report.log" 2>&1
```

Retain the closed report digest and hook digests from verified launch evidence.
Use only separately approved copies for [publication](../../../../scripts/rust_tools_benchmark/dec12/publication/README.md)
and [round costs](../../../../scripts/rust_tools_benchmark/dec12/round_costs/README.md).
Keep raw files private and require independent patch review.

## Fixed execution and interpretation

Run four fresh autonomous single-turn OpenCode sessions serially, Rust then
native on 01 and native then Rust on 02. Use `openai/gpt-6.1-sol#high`, identical
instructions, permissions, compaction, batching and environment. Native retains
all seven tools. Rust replaces only read, grep and glob with `cami_code_code_get`.
Preserve every pre-delivery catalog, model and effort check and paired first-send
instruction, block and skill hashes. A mismatch or unproven parity stops the
series. Charge Rust registration grace, every fallback and all failed attempts.
Keep the V6.1 stopped-writer intake, scratch checks and original offline grading.
Use 64 steps, 300 agent seconds and 150000 observed tokens per attempt with the
existing polling, 1 CPU, 1200 MiB and 128 PIDs. Keep the 120 s, 512 MiB, 1 CPU
offline grader. Preserve the V5 admission, pressure, telemetry, owned-resource
cleanup and evidence guards. Uncertain grading or cleanup stops progression.

Report paired ratios, equal-weight median and sums, retaining time unions,
normalized session usage, phase and attempt clocks and overlapping serialization
proxies separately. Hidden retries, actual tool billing and provider attribution
remain unknown. The two-pair development pilot cannot establish generalization
or a 2× claim. All V5 thresholds and limitations remain in force.
