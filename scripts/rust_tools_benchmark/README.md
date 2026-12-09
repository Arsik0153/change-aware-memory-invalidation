# OpenCode Rust tools development comparison

This compares real installed OpenCode builtins with the same agent and an explicit
Rust MCP profile. The default additive profile keeps native tools. The opt-in
replacement profile removes native read/grep/glob in the candidate and keeps
native shell, patch, execute and other fallback. The baseline always keeps all
its normal tools, batching and parallel calls. No extra native call or candidate
tool use is forced. Inventory/schema changes and startup are part of the combined
candidate, not an isolated Rust CPU effect.

The four small authored cases cover navigation, a bounded retry bug, cross-file
header redaction and a two-turn dirty followup. They are disclosed development
fixtures. Public starter tests are deliberately incomplete; trusted behavioral
checks live outside the agent runtime and run after its container stops. The
dirty task includes the initial read, an explicit external source change and a
cross-file API change in one session. It is not an independent holdout.

Build the runtime once, after other compilation finishes. It preinstalls normal
Git/rg/Python tools equally for both arms. Freeze the resulting immutable image
ID, optimized Rust executable, OpenCode binary, controller, prompts, fixtures,
grader and configurations before any task models. Build cost is shared study
setup, recorded separately from workflow latency.

```sh
docker build --pull=false -t cami-rust-tools-dev:20261209 \
  -f scripts/rust_tools_benchmark/Dockerfile scripts/rust_tools_benchmark
docker image inspect cami-rust-tools-dev:20261209 --format '{{.Id}}'
.venv/bin/python -m unittest discover -s scripts/rust_tools_benchmark -p test_contract.py -v
.venv/bin/python scripts/rust_tools_benchmark/run.py freeze \
  --image sha256:EXACT_IMAGE --rust-binary /absolute/release/cami-code-tools \
  --out runs/NEW_PROTOCOL --repetitions 1
.venv/bin/python scripts/rust_tools_benchmark/run.py run \
  --protocol runs/NEW_PROTOCOL/protocol.json --out runs/NEW_EXECUTION \
  --run-model --max-attempts 2
.venv/bin/python scripts/rust_tools_benchmark/run.py analyze \
  --protocol runs/NEW_PROTOCOL/protocol.json --out runs/NEW_EXECUTION
```

The first invocation admits at most one pair. Continue only after checking its
quality, usage reconciliation, actual tools, errors and resource receipts. The
same command skips immutable terminal attempts, including failures, and refuses
an incomplete attempt. Operational or usage failures stop further paid work.
Never change a sealed protocol or silently rerun a failed attempt. New fixes need
new protocol and execution directories. The fixed random seed chooses initial
arm order before results; repetitions alternate that order. Five repetitions are
for a separately authorized milestone, not the initial diagnostic pair.

The primary clock includes source copy, initial Git, container/auth/MCP startup,
all model/tool turns, cleanup, offline grading and durable result. Only the final
timing receipt write is outside it. Shared image/binary builds, provider-proxy
setup/cleanup and experiment authoring are separate recorded study setup.
Both auth/native smoke attempts should be passed through `--setup-evidence` when
freezing this development experiment. These are setup failures/successes, never
paired efficacy observations.

Tokens are the sum of disjoint native input, output, reasoning, cache read and
cache write. Missing or partial usage stays unknown; all failed attempts remain
in the schedule. Session components must reconcile to all completed assistant
messages across every API page. The API may return a next cursor even on its last
nonempty page, so export follows it to an empty page. Hidden provider retries,
raw provider missingness and actual billing cannot be certified. Per-tool token
attribution is explicitly unknown without the real serialized request spans.
Tool state and output prove execution; `executed:false` also occurs on successful
native reads. Tool intervals/bytes are secondary, not agent latency or token
estimates. Requested model ID is pinned locally; immutable remote weights are
not attested. Provider-reported service tier is retained separately.

Each workflow gets a fresh bounded UID65534 Docker container, private state,
ordinary source tree and one initial Git commit. Neither the host checkout nor
gold, grader, answers, other attempts or Docker socket is mounted. A reused
internal network and allowlisted HTTPS proxy restrict worker egress. Native
permission checks are a framework boundary: runtime credentials share the tool
UID, as in the repository's existing container harness. No stronger credential
isolation claim is made. The grader runs separately, offline and read-only.
Evidence export reuses the repository's fail-closed redactor and removes private
state only after proving writers stopped. No credential body is logged.

The host is shared. One model container at a time; no overlapping compilation.
Admission requires 768 MiB available RAM and 5 GiB disk before another session.
The container has one CPU and 1200 MiB RAM. Keep all retained trial evidence below
2 GiB; inspect storage before continuing. A single repetition is a diagnostic.
Only a separate diverse independent evaluation with at least five repeats and
task-cluster uncertainty can support a 2x latency and 2x token claim at matched
quality. This script never promotes its disclosed development fixtures to that
claim.

Before a replacement-profile freeze, prove its actual serialized tool inventory
with the credential-free local Responses control. This uses the real pinned
OpenCode binary in a network-disabled container and synthetic credentials only.
It captures names and schemas, verifies native read/grep/glob are absent in the
candidate and MCP plus shell/patch fallback are present. It makes no real model
calls and does not establish token attribution for real provider requests.

```sh
.venv/bin/python scripts/rust_tools_benchmark/prove_inventory.py \
  --image sha256:EXACT_IMAGE --rust-binary /absolute/release/cami-code-tools \
  --candidate-profile replacement --out runs/NEW_INVENTORY_PROOF
```

Pass `--candidate-profile replacement --inventory-proof
runs/NEW_INVENTORY_PROOF/readiness.json` to `freeze`. The proof must match the
binary hashes, image and both actual base configurations. Its hash is then pinned
and checked on execution. The additive protocol is a separate configuration.

The v2 diagnostic was explicitly stopped after six of eight attempts. Four
completed shell tools contained exit 1 from an inherited PYTHONSAFEPATH setting,
then recovered with PYTHONPATH. Their original costs and records remain. Future
workers clear PYTHONSAFEPATH only in the native child environment, keeping trusted
worker imports separate. Shell `metadata.exit` is captured alongside tool status;
completed is not synonymous with a successful command. An explicit `STOPPED.json`
blocks continuation; a changed runtime requires a new protocol.

## Real-library development adapter

`real_cases.py` exports every tracked blob from a pinned Git commit with
`ls-tree`/`cat-file`; archive export-ignore rules cannot silently remove tests.
It preserves declared relative in-root symlink chains, including the Requests
certificate links, and rejects outside links, changed links, hardlinks and
special files. The model receives one new Git commit, not upstream history.

`Dockerfile.real` prepares ordinary project virtual environments once. Standard
editable installation points to the live `/workspace/src` mount; base source is
removed from the image. No per-trial pip/venv work or custom PYTHONPATH is needed.
Actual outside-cwd imports and dependency versions are recorded before admission.
Per-repository immutable images are equal between native and Rust arms.

The host-only case package lives under
`experiments/real-code-development-20261209-v1`. Its graders, admission-only
reference patches and answers never enter the model's mounts or prompt. A worker
checks actual mount visibility and ordinary import provenance. After stopping
that container, grading restores canonical base tests/config and overlays the
candidate production package. Existing test edits, added tests and changes
outside the package are reported separately and cannot replace trusted tests.
Navigation also requires unchanged non-cache inputs, hashes, executable modes
and pinned links. Generated pytest/Python caches are explicitly excluded.

The real freeze takes `--real-manifest`, `--real-preparation` and
`--runtime-images`. It preserves all four declared real cases and all four tiny
controls; `--tasks` cannot filter away controls. Real cases come first, so
`--max-attempts 2` admits only the predeclared first real pair. Strata are reported
separately, with equal task weight only for a complete combined matrix, never by
pooling outcomes from an older candidate version. Real workflows have symmetric
300-second/150,000-observed-token limits and 64 agent steps; control limits stay
unchanged. Each image requires a matching actual inventory proof; use
`--agent-steps 64` for real-image proofs and pass their paths with repeated
`--image-inventory-proof` options. All source, image, model, evaluator, admission
and proof identities are frozen before execution. The existing turns list also
supports later chronological nav-to-edit sessions; charge their initial setup
and all prior turns, and evaluate warm and cold strata separately.

## Provider transport and shell environment

The first real v4 protocol stopped at six of sixteen attempts. Its Requests
edit pair passed the canonical grade but inherited provider proxy variables in
ordinary shell tests, causing failed commands and recovery. All costs remain.

Future protocols load `task_env_plugin` in both arms. The supported OpenCode
`api.shell.hook('create.before')` restores the eight upper/lowercase proxy keys
from an explicit task overlay before the command executes. That overlay starts
with the immutable image's defaults and optional declared project overrides,
before the harness injects provider routing. Controller host proxy values are
never implicitly imported. Provider process environment and network confinement
remain unchanged. Explicit assignments or exports inside a command still work.
The audit logs changed key names and whether provider environment stayed equal;
it logs neither command text nor proxy values, which may contain credentials.

`prove_task_env.py` runs actual OpenCode session shells with `--network=none`,
no real credentials and no model requests. It checks empty task defaults,
project proxy defaults, explicit command assignments and the upstream Requests
checks affected by this specific inherited-environment problem. Their skips
remain explicit; this is a runtime regression proof, not whole-project quality
or performance evidence. A new inventory proof and freeze are required before
any later paid comparison.

Startup now waits for the supported `/api/plugin` active states of the required
installed tools and boundary plugin, alongside the existing MCP connected check.
Replacement additionally requires native read/grep/glob plugins to be absent.
The fence has a 30-second deadline and records polls, elapsed time and observed
states. It replaces the unconditional one-second startup sleep prospectively;
existing results retain that sleep and all recorded costs. Completion polling
remains 250 ms. This is a readiness condition, not an asserted speedup.
`prove_task_env.py --readiness-only --rust-binary PATH` checks both installed
profiles followed immediately by actual session-shell execution, without models.

## Rust server interface profile

`--rust-profile context` selects the v6 server CLI `--profile context`: only
`code_context`, ordinary `code_read` and `code_apply` are exposed through MCP.
`--rust-profile compatibility` preserves `code_find`/`code_read`/`code_apply` and
omits the server flag, matching the binary's compatibility default. This is
independent of the additive/replacement native-tool setting. Native configuration,
public tasks, graders and budgets stay identical.

Pass the same explicit `--rust-profile context` to `prove_inventory.py` and
`run.py freeze` for v6. The actual serialized exposure proof requires the exact
profile tool names and rejects a compatibility proof for a context freeze. In
replacement mode, the expected seven names are `code_tools_code_context`,
`code_tools_code_read`, `code_tools_code_apply`, `execute`, `patch`, `shell`,
and `skill`; native still exposes its original seven tools. The protocol pins
this server profile separately from additive/replacement. A profile change alone
does not authorize any model calls.

A staged freeze may retain unrun images with inventory admission explicitly
deferred. The first task's image must already have the matching actual proof;
every paid attempt checks its own image before launch and refuses a deferred
image. Full task selection, grading, budgets and source/image pins stay frozen.
Readiness of unrun images is not claimed. Admitting another deferred image needs
a new reviewed freeze with its proof; the sealed protocol is not edited in place.

New freezes may explicitly select `--primary-latency client-observed`. This pins
the existing `phases.agent_interval_seconds` as client-observed task latency,
including prompt preparation, HTTP/polling and terminal answer capture after
readiness. Timer and worker behavior do not change. Full experimental workflow
time remains mandatory under `secondary.full_workflow_time`; the default stays
`full-workflow`. Historical frozen labels and results are unchanged. The legacy
`analyze` helper's `seconds` remains full workflow; a report must use the declared
primary field explicitly, alongside the full value.

## Chronological episode mode

`episode.py` adds a host-owned driver to the same worker/session. The cold loop
and its timers remain unchanged. A host-only `cami-real-episode/1` JSON manifest
contains `id`, positive `timeout_seconds` and `observed_token_budget`, and ordered
`turns: [{id, task_id, prompt}]`. Stage task records use the admitted real-case
interface; their canonical repository, package prefix, links and runtime image
must match. Each stage grader must check the cumulative public prefix semantics.
A previous navigation no-edit guard is not automatically reapplied after edits.
The host `episode` command accepts `--protocol`, `--manifest`, `--out`, `--arm`
and explicit `--run-model`. A separate admitted three-stage package can be loaded
with `--stage-manifest`, `--real-preparation`, and `--runtime-images`, through the
existing `real_cases.load_tasks` boundary. Its public prompts must exactly match
the episode plan; its IDs cannot replace earlier protocol tasks. Manifest hashes
are recorded before execution. This does not alter the cold four-plus-four freeze.

The worker's initial JSONL header has no turns. The controller sends only the
current prompt and an opaque sequence ID. Future prompts and evaluator assets
remain outside all mounts. A new matching user ID, completed assistant/tool
states, final stop and subsequent new idle are required for success; stale
session outcome alone cannot advance. The worker then waits for snapshot ACK.

The controller pauses only its labelled owned container, verifies Paused=true,
exports source and current answer/messages/usage, verifies inventories, then
unpauses and ACKs. Source export reuses the bounded strict link/special-file
policy. Saved stage directories are outside worker mounts and never reset the
live workspace. An ambiguous pause, export or resume stops future prompt delivery;
cleanup and failures remain recorded. Containers must be removed before the
controller dispatches each snapshot to canonical grading. Candidate production
deletions remain deletions; canonical tests/config cannot repair production.
Private evidence is sanitized after removal; original capture hashes and public
evidence hashes are separate because publication can redact text.

Final cumulative session usage is counted once. Stage receipts contain unique
message fences, cumulative normalized components, component/total deltas and a
per-turn client interval. The episode client interval also includes inter-turn
IPC, pause/export/ACK and the final handoff; full workflow additionally includes
setup, cleanup, all canonical grades and durable artifacts. These capture costs
are symmetric and never subtracted. Stage quality failures and unrun stages stay
explicit. No paid episode is authorized by implementing this mode.
An attempted prompt without a snapshot is `submitted_without_snapshot`, not
`unrun` or zero-cost. Pre-export terminal metadata preserves known cumulative
usage as a lower bound; unknown delivery/costs remain unknown. Only unsent turns
are unrun. Recovery and publication failures cannot silently advance the episode.

`prove_episode.py` is one synthetic two-turn integration control using actual
OpenCode, a local Responses stub and network=none. It proves source continuity,
distinct fences, a frozen background writer during pause, host-only future
prompt/grader mounts and cumulative synthetic usage. Its post-removal source
checks are synthetic, not admission of a real episode or a performance result.
Real BASE/reference cumulative grader dispatch still needs its separate author
admission before a new frozen paid protocol.
