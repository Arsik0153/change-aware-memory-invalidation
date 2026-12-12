# V5 prospective protocol for two real repository bugs

This document is part of the controller seal. No session or approval is implied.
Only full OpenCode sessions count. This small development comparison cannot
establish general superiority, a holdout result, or actual per-tool provider tokens.

## Independent inputs

The admission owner supplies a private UTF-8 JSON receipt outside the run root.
Each entry under `assets` has an absolute ordinary file path and its SHA-256.
Use canonical absolute paths without symlinks. The five names below are required. Include additional admission, dependency,
release and cost receipts as extra assets when their bytes are part of the decision.
The reviewer binds the release manifest to its binary and intended configuration,
verifies admission on the frozen bytes, and retains the receipt hash independently.
No credentials, requests or solutions go into this handoff.

```json
{
  "admitted_behavior_only": true,
  "assets": {
    "catalog":   {"path": "/ABS/runs/dec12-behavior-v5-admission/admitted/task-catalog.json", "sha256": "<digest>"},
    "admission": {"path": "/ABS/runs/dec12-behavior-v5-admission/admitted/verification.json", "sha256": "<digest>"},
    "release":   {"path": "/ABS/runs/dec12-product-v5/SHA256SUMS", "sha256": "<digest>"},
    "binary":    {"path": "/ABS/runs/dec12-product-v5/cami-code-tools", "sha256": "<digest>"},
    "template":  {"path": "/ABS/runs/dec12-product-v5/rust-tools.fast.config.template.json", "sha256": "<digest>"}
  },
  "costs": [
    {"phase":"task_preparation","scope":"shared","seconds":null,"observed_tokens":null},
    {"phase":"admission","scope":"shared","seconds":null,"observed_tokens":null},
    {"phase":"release","scope":"rust","seconds":null,"observed_tokens":null},
    {"phase":"prior_stops","scope":"shared","seconds":null,"observed_tokens":null}
  ]
}
```

Replace `/ABS` with the checkout root. The binary must have its reviewed
`catalog.json` sibling. The `release` key also accepts the pinned
`reports/rust-tools-2x-dec12/admission/behavior-v5/product-review.json`.
Both choices enforce the reviewed binary, template and MCP catalog hashes.

Use a nonempty `costs` array with all four example phase names represented.
Each row requires a nonblank phase, a scope and both numeric fields, each
finite and nonnegative or JSON null. Keep additional source and precision
fields. Count the 6.601956316-second diagnostic Docker admission once and
record both approximate Cargo clocks (59 and 65 seconds) separately from
unmeasured work. Keep unknown residual costs as additional null rows.
Replace the example costs with the full incurred ledger, including preprocessing,
admission failures, native validation, any preparatory work outside the runner,
and earlier preflight stops. Add rows as needed. Use `shared`, `rust` or `native`,
split mixed expenses and avoid overlapping clocks. Supply actual zeros only when
verified. Unknown quantities stay null and propagate into charged totals. Retain
additional resource, cache, billing or other available breakdowns in the ledger.
A stopped series keeps its own receipts. A separately authorized new study must
carry forward all sunk costs without replacing those receipts.

The runner independently checks the following SHA-256 pins.

| File | SHA-256 |
| --- | --- |
| `seal.json` | `441f2fb3b72a4c59387823dd68fbed7a9b0e9f2fce16d97afdd2940d8aa2f403` |
| `admitted/verification.json` | `33eabaa6845726bf9e6be989ee348c4843d741ddb44495b4cab0b0f8e04a90ec` |
| `admitted/task-catalog.json` | `dbf1719bfa29aadc38cbcfb9526441b5472bab4bd6ed0d9eaf4159c6bb77fe2e` |
| `SHA256SUMS` | `d28fce1d71590b61753aaafab8cb38427e533cfa4871a17d57f42d1b5fb61088` |
| `product-review.json` | `68d853d93fef1a61758f339921fc317bf0e13b179640531dd418742b0b9a9c6f` |

The runner reconstructs the catalog from the sealed inventory and six
base/reference/wrong receipts, including the recorded grades, process results,
task and image IDs, control outcomes, file pins and ordering. The original
admission directory must stay available through reporting.
The independent runtime admission receipt must contain `catalog_sha256`,
`docker: true` and `real_model_calls: 0`. The catalog contains exactly
two normalized `real_cases.load_tasks` repository records under `tasks`, each
with a stable ID, fixture inventory, safe links, immutable image ID, package prefix,
module, pinned grader and asset hashes, acceptance count, full regression counts
and ordered node IDs. Include the pinned public spec when available. Only a single
`{"prompt":"…"}` turn is accepted. The catalog hash binds the entire original text.
The independent reviewer must certify ordinary Russian behavior requests, no path,
symbol, search, strategy or tool hints, no injected context or fixture instructions
that compromise parity, no solution leakage, and negative base, positive reference
and wrong-fix controls. The runner checks structure and hashes. Semantic review
remains independent. No author or runner preparer needs to see the cases.

## Future executor only

Run from the repository root with Python 3.12 and assertions enabled. Use a single
private root on this host. Coordinate exclusive measurement time with the parent.
No builds, cleanup or unrelated benchmarks during measurement. Preserve printed
digests outside the run root and check them against the independent decision.
Redirect stdout and stderr to private files. Each command is separate.
Set `INPUTS` to the canonical receipt path and `INPUTS_SHA256` to the digest
retained by its reviewer. Stop after any failed command. Only the final report
may follow a stop. A fresh controller requires a new root, freeze and preflight.

```bash
umask 077
set -o noclobber
R=scripts/rust_tools_benchmark/dec12/behavior_v5/runner.py
D="$PWD/runs/dec12-behavior-v5-runner"
mkdir -m 700 "$D"
python3 -B "$R" freeze --root "$D" --inputs "$INPUTS" --sha256 "$INPUTS_SHA256" >"$D/freeze.log" 2>&1
```

Use the reviewed input receipt path and digest for `INPUTS` and `INPUTS_SHA256`.
Freeze checks the established stock catalog digest from the historical catalog's
tools array alone. It copies and hashes the approved binary, asks it only for MCP
initialization and `tools/list` against an empty directory, then seals that catalog.
There is no tool execution, authored provider request or task replay. Check
`freeze/protocol.json`, `freeze/seal.json` and the printed `protocol_sha256`.
Set `PROTOCOL_SHA256`, `CONTROLLER_SHA256` and `FREEZE_SHA256` from the
independently retained `protocol_sha256`, `controller_sha256` and `phase_sha256`.
Verify the controller against the reviewed checkout. Each subsequent phase
records all prerequisite receipt digests. Never derive trusted hashes from
the run directory at report time.

```bash
python3 -B "$R" preflight --root "$D" --sha256 "$PROTOCOL_SHA256" --controller-sha256 "$CONTROLLER_SHA256" --freeze-sha256 "$FREEZE_SHA256" >"$D/preflight.log" 2>&1
```

This future preflight uses the pinned local Docker images with network disabled.
It runs all four zero-turn startup checks with no auth transfer, user prompt,
model request, search, editing, grader or other task workload. It checks checkout,
normal module provenance, plugin and MCP readiness, session binding, no model
activity, stopped writers and private-state removal. Review the full preflight,
including the four results, costs and hashes. Set `PREFLIGHT_SHA256` to the
independently accepted `phase_sha256` for `preflight/phase.json`.

**Only a separately authorized real executor may use the following command.**
The existing private credential pipe and allowlisted network are entered here.
Never put credentials on the command line or in the receipt. The flags do not
confer authorization.

```bash
python3 -B "$R" launch --root "$D" --sha256 "$PROTOCOL_SHA256" --controller-sha256 "$CONTROLLER_SHA256" --freeze-sha256 "$FREEZE_SHA256" --preflight-sha256 "$PREFLIGHT_SHA256" --run-model >"$D/launch.log" 2>&1
```

Retain launch's printed `phase_sha256` independently as `LAUNCH_SHA256`.
After the terminal outcome or any stop, close the series once. If freeze failed
before writing a protocol, use the input digest. If it wrote one before failing,
retain its actual digest for reporting only. A phase directory is single-use.
No retry, substitution, exploratory paid run, resume, extra turn or selective rerun.

```bash
python3 -B "$R" report --root "$D" --sha256 "${PROTOCOL_SHA256:-$INPUTS_SHA256}" --controller-sha256 "${CONTROLLER_SHA256:-}" --freeze-sha256 "${FREEZE_SHA256:-}" --preflight-sha256 "${PREFLIGHT_SHA256:-}" --launch-sha256 "${LAUNCH_SHA256:-}" >"$D/report.log" 2>&1
```

Empty, missing or mismatched seals, an unreadable receipt or an incomplete
phase yield a partial report. Check `partial`, `issues` and each phase's
`verified` and `issues` fields. Partial reports preserve available clocks,
usage and attempts as diagnostics, suppress comparisons and close the root.
The phase inventory covers every regular evidence file, including the ledger,
nested proxy JSONL, cleanup, runtime and scrubbed worker receipts. The phase
receipt itself is covered by its external digest. Mutable model workspaces
are represented by the submitted inventory. Private state is never traversed.
External redirects, lock file and the final report are outside the phase seals.

Keep `report.json`, all phase receipts and logs private. Publish only separately
reviewed aggregates and digests. The hook stores counts, hashes and public tool
names only. Scrubbed session logs, prompt, source, answer and grading data remain
sensitive. A shared administrator account cannot enforce blindness by filesystem
permissions alone. Do not inspect private state or raw diagnostic logs.

## Fixed design and outcomes

* Sort both task IDs lexicographically. Run Rust then native on the first, native
  then Rust on the second. One worker, one fresh checkout, Git baseline and private
  state per session, no retained index, cross-session memory or controller actions.
  Host filesystem and provider caches may remain warm. Charge observed cache use.
* Use the established OpenCode binary, `openai/gpt-6.1-sol#high`, HTTP, automatic
  compaction, identical workspace boundaries, study permissions, batching,
  instructions, environment and task image within a pair. No helper agent.
  Native retains execute, glob, grep, patch, read, shell and skill. The release
  template supplies the replacement profile, disabled acquisition plugins, MCP
  timeouts and codemode. The harness binds the paths and retains the template alias `cami_code`.
  Only the staged worker's MCP readiness comparison changes to that alias.
  Check the sole candidate MCP function `cami_code_code_get`, absence of
  candidate native read/grep/glob and unchanged native inventory. Check
  workspace isolation, common permissions and instructions on both images.
  A tree with nested agent instructions or per-file access differences
  fails parity. The MCP tool can read hidden and ignored files inside its
  root and shell access is independent of that boundary.
  Only the product's unmodified tool descriptions and schemas enter the agent's
  catalog. The optional template agent directive is omitted to avoid directing an
  action. Native fallbacks stay enabled. Charge Rust's one-second registration
  grace and all startup, validation, shell, patch, test and fallback work.
* Seal full sorted function definitions, names and hashes per image and arm.
  Zero turns verify startup only. Actual serialization remains conditional.
  Validate the catalog, model and high effort at the
  pre-delivery hook on the first actual send and every subsequent send. Use the
  established aggregate counter plus the V5 model check. Request mismatch raises
  in the hook and invalidates the run. The hook cannot attest actual delivery,
  remote weights, hidden retries, billing or attribution. Reconcile hook records
  against assistant count and terminal normalized usage. Any discrepancy blocks
  the comparison. No special recovery or model intervention.
* Recheck input, controller, protocol, runtime, grader, image identity by immutable
  ID and fixture pins around every attempt. Save both image inspections
  before and after each attempt. Bind the worker and grader to the task image. Use the existing offline external
  grader after stopping the writer. Stage only submitted production code over the
  canonical checkout. Require exact acceptance count, ordered original regression
  IDs and counts, all executed and passing. Continue on a proven failure only when the process
  exits 1 with matching raw JSON, task, verdict, exact check count, ordered
  nodes, all regressions executed and consistent failed checks or test
  failures. Missing checks, skips, errors, timeouts and contradictions stop
  the series with unknown quality. Stop on infrastructure, guard, cleanup, usage, grading-evidence
  or wire failures. Restore standard Git modes in private fixture copies and
  provide a read-only grader copy for the isolated UID. Pin both originals and
  copies. Keep all attempted, partial and unstarted rows. Independent
  review of patches for bypasses, hardcoding and unintended edits is still required.
* Limits per session are 64 steps, 300 agent seconds, 150000 observed tokens
  (polling can overshoot), 1 CPU, 1200 MiB and 128 PIDs. Offline grading uses
  1 CPU, 512 MiB and 120 seconds. Admission needs 768 MiB available and 5 GiB
  free disk. Stop below 512 MiB available, below 5 GiB free, at 2 GiB study
  evidence, on missing or regressing telemetry or on the recovery-v2 pressure
  rule. Five intervals totaling at least five seconds must each exceed 16 MiB/s
  swap-out with availability below 768 MiB or full memory PSI avg10 at least 5%.
  Keep the first cause and follow-ups, resource samples, cgroup and cleanup receipts.
  The in-memory stop survives receipt write failure. Track creation before
  issuing Docker commands, interrupt racing starts and require the fresh
  ownership label and full ID for removal. Keep timeout and forced-removal
  results in `cleanup.json`. Successful Docker listings must confirm absence
  of workers, graders, proxy and network. Daemon errors block continuation.
  Check any unresolved cleanup before further work.

## Accounting and interpretation

Per-attempt monotonic clocks run from before verification and checkout through
durable result, external scoring, cleanup, aggregate checks and post-verification.
Phase clocks include shared setup, owned network teardown, stops and receipt
hashing. They exclude the final clock write, human approval gaps and later report
rendering. Count each phase once. Charge each row its preflight and launch clocks,
split Rust binary copy and catalog setup over its two rows, and remaining common
overhead over four. Split external ledger rows over their scoped sessions. Report
original session usage and charged totals separately. Preserve incomplete phase
costs even when there is no pair to compare.

Use equal task weights, both Rust/native ratios in schedule order, their median
and absolute sums. Missing measurements or nonpositive denominators give null.
Session usage equals normalized input + output + reasoning + cache read + cache
write, checked against unique assistant messages. Tool time is the union of all
reported ran-to-completed intervals in milliseconds divided by 1000. Overlaps
count once. Per-tool unions are diagnostic and nonadditive. Missing endpoints
invalidate the union. Shell and execute may include tests and fallbacks whose
intent cannot be reliably classified. Keep their entire cost.

The repeated-field proxy counts canonical `tools` and function calls and outputs
in `input` on each hook with o200k_base. Full raw-body proxy includes instructions
and remaining input. Do not add proxy categories or confuse them with measured
usage. Generated-only arguments, injected context outside these fields, unseen
sends and provider-side work cannot be fully attributed. True tool tokens remain
null. Simultaneous median tool-time and actual tool-token ratios ≤0.5 would require
equal verified quality, full telemetry and no regression in charged total time or
usage. The separate historical full-workflow target is ≤0.5 for both total ratios.
Two development pairs and a proxy cannot establish the strict goal. Include every
failure and unknown even when a diagnostic ratio looks favorable.
