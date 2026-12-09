# OpenCode Rust tools development comparison

This compares the real installed OpenCode builtins with the same agent plus the
Rust MCP tools. Native grep, glob, read, shell, editing, batching and parallel
calls remain available in both arms. No extra native call or candidate tool use
is forced. Additional MCP schemas and candidate startup are charged.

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
