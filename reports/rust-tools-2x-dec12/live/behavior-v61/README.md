# V6.1 prospective paired development pilot

This document is part of the controller seal. No execution is authorized here.
[V5](../behavior-v5/execution.md) is closed with unknown quality. Its first task
has already been seen by a V5 session. Never access that candidate, regrade it,
resume that series, select outcomes or replace a task. Both admitted Russian
requests, original task bytes, images, controls, graders and ordered regression
IDs stay fixed. Only four **new** single-turn model sessions are scheduled,
one at a time, in ascending task ID order, Rust then native followed by native
then Rust. No repeats, scripted actions, prompting about tools, search hints,
extra turns, helper agents or shared memory. This is a development sample.
Neither generalization nor a 2× claim is possible.

The [V5 rules](../behavior-v5/README.md) for admission, access review, guard,
permissions, resources, timing, outcome validation and accounting apply with
the changes below. The new schema is `cami-dec12-behavior-v61/1`. Its source
pins include all 43 original dependencies (controller SHA-256
`015b51593f598638f9a51240ae8600f5d516631b694f3cce455e88845904f0ba`),
all V6.1 Python files, this README, V5 preflight and execution records and the
[release note](../../../../docs/rust_tools_v61_release_2026-12-12_ru.md).
The separate input digest binds all reviewed external bytes. No V5 run
directory is an input.

## Private handoff

From this checkout root use Python 3.12 with assertions enabled. These commands
run only generic local tests and compute the controller digest.

```bash
R=scripts/rust_tools_benchmark/dec12/behavior_v61/runner.py
python3 -B "${R%/*}/test_local.py"
python3 -B "$R" controller
```

The independent release reviewer supplies a UTF-8 JSON file outside the release
and study roots after verifying the actual source, material changes, binary,
configuration and catalog. Required fields follow. The example pins come from
the public release note and require independent verification.

```json
{
  "schema": "cami-v61-release-review/1",
  "profile": "fast",
  "server_alias": "cami_code",
  "materially_new": true,
  "pilot": "conditional_go",
  "checksum_index_sha256": "e92b84101e07f519c34da197a4028de4a30ec93f1fa860d19a83f634a27437e6",
  "release_files_sha256": {
    "cami-code-tools": "ec3f5be50af6ba0f48e0f29b949b0b646f19df55ccae81d45b49c26a4a4a208b",
    "rust-tools.fast.config.template.json": "b73bb0034aa21290394f29048e950778a9bd2232fa346e50e2fa376e6244680d",
    "catalog.json": "bf11ffe4f9e9ed3e3ebd5efa674f4bdd3e6a049d7a860894ab3cf976e2baaadc"
  }
}
```

The admission owner separately reviews and hashes a fresh private input file.
Replace `/ABS` with the canonical checkout path. Use ordinary single-link
files, no symlinks. Supply the above SHA-256 values again in the assets.
The controller checks every line in the pinned 27-entry SHA256SUMS, including
nested correctness fixtures, then binds the three exact sibling paths to the
independent review. The catalog is the MCP result object with a `tools` array.
Additional evidence assets may use other names. Keep credentials, solutions,
task text and candidate material out of both handoffs.

```json
{
  "schema": "cami-v61-inputs/1",
  "controller_sha256": "<reviewed controller command digest>",
  "admitted_behavior_only": true,
  "incremental_costs_only": true,
  "assets": {
    "v5_inputs": {"path": "/ABS/runs/dec12-behavior-v5-inputs/inputs-v2.json", "sha256": "68a9be6fdeef40cb9b686dd547308d51a656f8f487c0b7738a4a981d47fcdca4"},
    "release": {"path": "/ABS/runs/dec12-product-v61/SHA256SUMS", "sha256": "<index digest>"},
    "binary": {"path": "/ABS/runs/dec12-product-v61/cami-code-tools", "sha256": "<binary digest>"},
    "template": {"path": "/ABS/runs/dec12-product-v61/rust-tools.fast.config.template.json", "sha256": "<template digest>"},
    "product_catalog": {"path": "/ABS/runs/dec12-product-v61/catalog.json", "sha256": "<catalog digest>"},
    "review": {"path": "/ABS/runs/dec12-behavior-v61-inputs/review.json", "sha256": "<review file digest>"}
  },
  "new_costs": [
    {"item": "v61.build", "phase": "release", "scope": "rust", "seconds": 63.59, "observed_tokens": 0, "source": "warm build including wrapper, rounded"},
    {"item": "v61.engineering", "phase": "task_preparation", "scope": "shared", "seconds": null, "observed_tokens": null}
  ]
}
```

Expand the example to cover **only incremental expenses outside the new phase
clocks**. Include V6 and V6.1 work since the prior ledger, failed checks,
review, preparation and earlier stops. Split mixed costs. Each item must be
unique and match `v61\.[a-z0-9_.-]+`. Use phases `release`, `task_preparation`,
`admission` or `prior_stops` and scopes `rust`, `native` or `shared`. Include
the Rust release. Keep seconds and observed tokens nonnegative finite or null.
Charge the warm wrapper once, including its 63.57 s inner build. Preserve CPU,
memory, uncertainty and provenance separately. Zero requires proof. Unknown
residuals propagate. The reviewer must check semantic nonoverlap.

The pinned [V5 pre-execution handoff](../../admission/behavior-v5/inputs-v2.md)
supplies all original admission assets and its 19 unmodified costs exactly once.
The controller revalidates the frozen inventory, original release, task catalog
and all six controls. It appends the following sunk costs automatically from
[V5 preflight](../behavior-v5/preflight.md) and [execution](../behavior-v5/execution.md),
rounded to published microseconds.

| Scope | Seconds | Observed tokens | Basis |
| --- | ---: | ---: | --- |
| Rust | 82.809848 | 92183 | 0.023689 setup + 5.896803 and 5.561518 startup + 71.327838 attempted session |
| Native | 9.312248 | 0 | 4.664099 + 4.648149 startup only |
| Shared | 3.720680 | 0 | Remainder of the three phase clocks totaling 95.842776 |
| Shared residual | null | null | Unmeasured V5 work and usage |

Never submit these rows again. Do not separately add the V5 Docker admission,
Cargo clocks, agent interval, nested tool times, proxy counts or old phase totals.
The original failed session stays outside the new pairs. Use equal per-scope
shares over two or four rows, as in V5. Keep original session measurements
separate. Full charged totals remain unknown.

## Future execution by the authorized owner

Use one exclusive measurement slot, no concurrent builds, cleanup or unrelated
benchmarks. Use the single fresh private root below. Save all printed hashes
independently and check them against the review. Run each command separately.
Any error closes progression. Report once even on a stop. Never retry a phase.

```bash
umask 077
set -o noclobber
R=scripts/rust_tools_benchmark/dec12/behavior_v61/runner.py
D="$PWD/runs/dec12-behavior-v61-runner"
INPUTS="$PWD/runs/dec12-behavior-v61-inputs/inputs.json"
mkdir -m 700 "$D"
python3 -B "$R" freeze --root "$D" --inputs "$INPUTS" --sha256 "$INPUTS_SHA256" >"$D/freeze.log" 2>&1
```

Use the independent input digest for `INPUTS_SHA256`. Freeze includes the
mandatory offline intake admission. It seals the new staged runtime, checks
the MCP catalog against an empty directory using only initialization and
tools/list, then runs the admitted base, reference and wrong controls for each
image through the new intake and unchanged external grader. Docker runs without
network or pulls. No model or credential transfer occurs. Require all six
expected outcomes, exact failure lists, all ordered original regression nodes,
accepted imports and test isolation. Review `freeze/controls/<id>/<role>/`,
`prior-costs.json`, `protocol.json`, `seal.json`, ownership, cleanup and phase
evidence. The new control work is shared freeze time. Retain the accepted
`protocol_sha256`, `controller_sha256` and `phase_sha256` as `PROTOCOL_SHA256`,
`CONTROLLER_SHA256` and `FREEZE_SHA256`.

```bash
python3 -B "$R" preflight --root "$D" --sha256 "$PROTOCOL_SHA256" --controller-sha256 "$CONTROLLER_SHA256" --freeze-sha256 "$FREEZE_SHA256" >"$D/preflight.log" 2>&1
```

Review all four `preflight/<attempt>/result.json` receipts and associated
checkout, zero-turn, zero-usage, no-hook, import, plugin, image, model, boundary,
network-none and cleanup evidence. Preflight has no grader, auth transfer,
model or prompt. Recheck common access, permissions, environment and instruction
sources independently. Retain the accepted phase digest as `PREFLIGHT_SHA256`.
The controller rechecks individual sessions before launch and report.

**Only after separate approval of these results and explicit paid authorization**
use the following command. The existing private credential pipe and allowlisted
provider network apply only here.

```bash
python3 -B "$R" launch --root "$D" --sha256 "$PROTOCOL_SHA256" --controller-sha256 "$CONTROLLER_SHA256" --freeze-sha256 "$FREEZE_SHA256" --preflight-sha256 "$PREFLIGHT_SHA256" --run-model >"$D/launch.log" 2>&1
```

Retain the launch phase digest as `LAUNCH_SHA256`. For early failure use the
actual protocol digest if written, otherwise the input digest. Missing or
unverified phases force a partial report. Never derive trusted hashes from
working copies at report time.

```bash
python3 -B "$R" report --root "$D" --sha256 "${PROTOCOL_SHA256:-$INPUTS_SHA256}" --controller-sha256 "${CONTROLLER_SHA256:-}" --freeze-sha256 "${FREEZE_SHA256:-}" --preflight-sha256 "${PREFLIGHT_SHA256:-}" --launch-sha256 "${LAUNCH_SHA256:-}" >"$D/report.log" 2>&1
```

Keep all files private. Independently retain the closed `report.json` digest
and hook file digests from the verified launch inventory for the existing
[publication procedure](../../../../scripts/rust_tools_benchmark/dec12/publication/README.md).
Review patches independently for bypasses, hardcoding and unrelated changes.
Do not publish raw records or give product authors access to the tasks.

## Symmetric intake, limits and interpretation

The host checks the checkout and absence of top-level `.pytest-tmp` before
starting Docker. The staged worker checks absence again after binding and
before any prompt. A missing proof fails closed. After proven removal of the
writer, a descriptor-based scan opens no symlink or multiply linked file.
Limits cover the whole tree including Git and discarded artifacts, with
64 MiB regular bytes, 16384 entries, 48 components and 1024 path bytes.
The sole scratch exception is a new top-level ordinary directory with that
exact name, absent from the source prefix, tests and original inventory.
No nested namesakes, replacement links, hardlinks or special files. Only
scratch links to recorded ordinary files or directories under that same tree
are accepted. Validate each relative component (including confined parent
steps) or the exact guest prefix `/workspace/.pytest-tmp/` lexically. Reject
escapes, ambiguous components, dangling targets, indirect links and ancestors.
No link target is opened. Resource monitoring also counts links without
following them. The startup checks establish when scratch appeared. Its author remains unknown.

The sealed private `intake.json` records types, paths, modes, sizes, file and raw
target digests, destinations and all submission changes including caches.
A failed scan retains available records and the untouched workspace. No
inspection is attempted while writer removal remains unproven. Git and scratch
never enter the ordinary submission copy. The unmodified adapter records source,
test and outside changes in `submission-inventory.json` and overlays only the
production package onto the canonical fixture. All acceptance checks and full
ordered regressions must execute. A proven negative outcome stays in the series.
Any uncertain verdict, guard, cleanup, receipt or parity failure stops it.

Both arms keep the pinned OpenCode configuration, normal permissions,
automatic compaction, batching and `openai/gpt-6.1-sol#high`. Native retains all
seven tools. Rust replaces only read, grep and glob with `cami_code_code_get`.
No template directive enters the session. The existing pre-delivery gate checks
every schema, model and effort. The first hook additionally hashes canonical
instructions, ordered system/developer input blocks and the skill definition
and counts their bytes and blocks. Pair mismatches stop progression. This
cannot attest hidden instructions, actual delivery, remote weights or loaded
skill contents. No instruction text is exported by the hook.

Keep all V5 limits and clocks including cleanup, validation, intake, scoring
and shared phase overhead. Report both Rust/native pairs, equal-weight median
and sums. Tool intervals use their union. Normalized input, output, reasoning,
cache read and write are counted once. Repeated-field and full-body o200k_base
proxies overlap. Actual tool tokens, hidden retries and billing remain unknown.
The simultaneous ≤0.5 tool time and actual tool token thresholds require equal
verified quality and no charged total regression. The separate historical
full-workflow target requires both total ratios ≤0.5. Neither can be established
by this pilot.
