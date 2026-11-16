# Continuous source context through the existing Shell tool

## Problem

`selective_context.py` already owns selection, budgets, parser caching and explicit legacy receipts. Its `seen[path:first-last] = fragment_hash` can only recognize the identical fragment. `run_task.py::observe_requests` records timeline assistant/tool observations but does not establish retained context or causal consumption; `forward` always creates a new session. The private container worker, unlike the ordinary shared service, checks configuration provenance and disables automatic compaction. It is the appropriate lifecycle owner. The new opt-in path must make delivery conditional on one particular retained conversation and must never convert a completed read, a successful CLI exit, or an old file path into acknowledgement.

## Usage (caller's view)

The user explicitly selects continuous source mode on the private runtime. Legacy/v2 and the existing selective mode keep their behavior. Initial prompt instructions name the ordinary Shell command and keep ordinary Read/Search/Shell tools available:

```text
Relevant source context follows. For further source context, invoke through Shell:
  cami-source get --query 'where request retry is decided' --budget 1800
  cami-source get --path src/retry.py --lines 20:70
CAMI marks a range retained only when the runtime verifies it in this session.
If no confident match is found, use ordinary source tools.
```

Worker call site, before the first model prompt:

```python
# Worker has already created its private service/session, checked provenance,
# and established the runtime gate. This binding stays private and unpublished.
write_private_binding(url, session_id, local_auth, workspace, control_stamp)
source = SourceSession.attach(private_binding, private_source_state)
start_worker_thread(source.serve, query_only_socket)
source.prompt(user_task, source_budget=1800)
```

Model call site, through the unchanged native Shell tool:

```sh
cami-source get --query 'retry delay and associated tests' --budget 1800
```

Its output is a bounded packet with source for unknown/changed ranges and precise retained-range references where authorized. It includes an opaque packet marker. There is no model-facing `ack` command. A lost tool response remains pending and retransmits. If the controller is unavailable the CLI performs a fresh, self-contained retrieval; it cannot load stale coverage from disk.

Worker continuation call site:

```python
# Same SourceSession and same private session, not a fresh run_task session.
source.prompt(follow_up_task)
# Only at idle, if compaction is needed:
source.compact()  # revoke old generation before the remote transition
source.prompt(next_task)
```

These are design call sites, not proposed extra public lifecycle stages. `prompt` owns preparation and prompt admission; callers cannot independently reconcile or acknowledge.

## Shape

Two whole architectures were considered.

**A. Native Shell CLI with a worker-owned controller (recommended).** One new `integrations/opencode/source_session.py` contains SourceSession, context reconciliation, native-read parsing, the narrow query-only local endpoint, CLI client and source receipt persistence. The private worker instantiates it after session creation and before prompt admission, then serves the endpoint concurrently with its existing monitor. A model Shell subprocess requests source and prints the response. It does not possess local OpenCode authentication or select a binding. Only the resident owner writes continuous delivery state. The existing source helper gets a small extraction separating planning/rendering from legacy receipt persistence; both retain the same selection and incremental index. A separate schema/directory prevents old `ack` or user-supplied epochs from promoting continuous receipts. Native tool catalogs stay identical between benchmark arms.

**B. Dedicated MCP source tool.** A single server process owns the same reconciliation/receipt state; the worker binds it before the initial prompt. The model calls `source_context({query, budget})`. A worker control channel serializes initial-prompt admission and manual compaction with MCP source calls. Exact server-result envelopes are simpler to associate with tool IDs, and the CLI socket disappears, but dynamic binding/control still exists. Native read verification, consumption fences, runtime ownership, and provider composition remain necessary. MCP does not confer consumption or retention. It adds a catalog entry, schema tokens and first-request registry readiness to the experiment. The installed worker already documents registry settling as unproven; that is material new uncertainty with no retention advantage.

A's interface is deeper: `prompt` and a query command hide the full evidence protocol. B hides command parsing but exposes a new model tool plus a worker/server control relationship. Choose A unless a concrete provider-format experiment proves Shell response clipping is unavoidable while MCP source text survives within the exact supported envelope. Both must otherwise run with identical native tools and both are opt-in.

The continuous owner's data is a bound runtime/session generation plus pending source packets, retained witnesses and existing check receipts. Source versions are whole-file hashes; coverage is verified per line, grouped into intervals at rendering. For a current `(path, file_sha)` the owner unions live witnesses, then splits each selected range into missing/retained contiguous pieces. A native read of lines 10–30 followed by a requested excerpt 20–50 sends 31–50 and references 20–30. It never joins code across an undisclosed gap. Initially invalidate every witness for a file when its whole-file hash changes; retaining unchanged lines across edits can be a later independent feature. Parser caches survive receipt invalidation because they are version-keyed computation, not delivery evidence.

A witness binds source line hashes/range and current file version to the exact retained assistant message, tool ID, returned text digest and later retained assistant request fence. On every source request, rebuild coverage from authoritative active context, never a monotonically accumulating historical seen set. A source packet must likewise be found with its marker and exact content in retained context and have a later assistant request fence. Tool status `completed` alone creates only a candidate. The later assistant request's creation time must be strictly after the tool completion time, and retained ordering/parent relationships must agree; ambiguous clocks or ordering produce no witness. A same assistant message continuing to complete its tools is not a later request. `executed:false` is ignored as consumption evidence.

For native Read, parse only the installed, pinned renderer: `Read file src/a.py, lines 1-2` and contiguous numbered source lines. Resolve header/input paths into the bound repository, reject escaping/symlink ambiguity, validate range/input agreement, require completed textual content with no unexplained fragments, and compare returned line bodies byte-for-byte with an immutable current snapshot. Only supported lossless UTF-8/LF representations qualify initially; unsupported CRLF, clipping, ellipsis, encoding loss or ambiguous final-line handling retransmits. A file changing during validation invalidates that response. Never infer native source from arbitrary Shell commands. The sole Shell exception is this controller's own packet, correlated to a pending receipt and exact retained tool text.

Omission requires **both** independently verified conditions:

1. A runtime-owned retention lease binds the private service instance, installed binary/config identity, session/workspace, controller generation and uninterrupted exclusive transition ownership. The lease spans the next automatic model step that can consume an omitted response, not merely the context GET call. Automatic compaction is disabled, manual compaction and new prompt admission go through the worker, and restart/liveness uncertainty revokes the lease. A stamp binds identities; the exclusive runtime gate is the guarantee. A model-editable marker is not proof. If the runtime cannot actually prevent another writer or a model shell from controlling the service, strict omission is blocked.
2. A pinned composition proof establishes how the returned Read/own-Shell content is composed into the next provider request, including clipping/truncation limits. The currently available schema does not prove this. Until the experiment establishes a supported envelope, all source replies remain self-contained even inside the private runtime. A later assistant fence is necessary but cannot by itself establish exact provider-visible content.

Read full active context and reconcile compaction history. Missing context, malformed content, uncertain completeness, changed identities, disappeared witnesses or observed compaction invalidate usable coverage. If completeness cannot be certified, drop all omission authorization for that request. Do not use SSE as authority. A clean removal of one known witness removes only its ranges if the rest of the context is certified complete; unexplained discontinuity resets the generation. Stage pending metadata before replying, write atomically, and treat all uncertain/crashed sends as undelivered. Restart creates a fresh generation and retransmits. Duplicate queries are safe; duplicate stable message/tool IDs never double count.

Manual compaction is an idle-only transition: stop new admission, drain source calls, durably revoke generation, perform compaction, verify service/context, and resume with full packets. If generation revocation cannot be recorded, do not compact or send omitted content. Check receipts stay tied to exact versions and continue describing checks only; they cannot authorize source omission.

Data structure decisions follow boundary-discipline (parse context privately), model-the-domain (pending versus witnessed coverage), separate-before-serializing-shared-state (one resident owner; CLI submits requests), make-operations-idempotent (crashes cost retransmission), and minimize-reader-load (worker → SourceSession → source helper). Public signatures and private evidence shapes appear in `design.py`. Keep API transport dictionaries, credential structures and persistence schemas out of the public interface.

## Synthesis decision

Candidate recommendation: use A as the base. Preserve B only as an evaluated alternative, not a second production route. The arena synthesizer should fill the cross-candidate decision.

## Tradeoffs accepted

- We accept a tiny local source request endpoint in exchange for one state owner and unchanged native tool catalogs. It exposes source queries only; no prompt/reset/compaction/auth operations.
- We accept conservative whole-file invalidation in exchange for simple source-version correctness while still deduplicating overlapping ranges within an unchanged version.
- We accept retransmission after uncertainty, crash or unsupported renderer shapes in exchange for never omitting source on dispatch or historical memory alone.
- We accept a full active-context read for each source query initially in exchange for an auditable authority. Add no cache/delta protocol until measurement proves this is the limiter.
- We accept initially disabled omission in exchange for establishing provider composition instead of assuming it from persisted history.

## Alternatives considered

Dedicated MCP source server was a viable alternative, but it adds catalog/readiness/binding behavior and still needs the same runtime lease and provider composition proof. Its structured arguments do not buy the correctness advantage required to justify changing the tool surface. A stateless CLI that directly opens and mutates the receipt JSON was rejected: it spreads lifecycle knowledge into every subprocess and a file lock cannot prevent compaction after a context GET. A shared-service polling adapter was rejected: it has no retention lease and must always retransmit.

## Open questions and risks

- Can the runtime demonstrate exclusive service transitions, including isolation of control credentials from model Shell processes, rather than infer ownership from private deployment and a stamp? If not, omission remains disabled.
- What exact Shell/Read result sizes and total history sizes survive provider composition in this pinned runtime? A documented or instrumented proof must bound authorization; an observed successful model answer cannot prove absence of clipping.
- Does message creation ordering correspond to a real later provider request for every supported continuation path, and can ambiguous cancellation/error paths be rejected conservatively? Prove with a local provider recorder.
- Can the active-context route establish a complete result with the pinned implementation under pressure, or must incomplete/truncated responses always reset receipts? Until established, reset.

## Experiments before omission is enabled

Use public synthetic source only; no hidden task content, gold fixtures, final results or live provider tokens. None of these experiments is executed by this sketch.

1. Run a non-model runtime probe that verifies the private binding exists before prompt admission, auto compaction is false with proven config provenance, only the worker can invoke transitions, and controller loss/restart revokes capability. Attempt an unauthorized transition through the model's permitted shell environment. A successful attempt is a hard blocker until access enforcement is fixed.
2. Use the pinned OpenCode service with a local scripted API-compatible provider recorder. Have it emit native Read and own Shell source requests, then capture the exact next provider payload. Establish line rendering and envelope limits, tool completion versus later request ordering, and what cancellation/error/`executed:false` means. Exercise long Read output, long Shell output, near-context-limit history, CRLF, Unicode, missing newline, forged packet markers and missing text. Reject rather than extrapolate beyond tested/pinned limits. The recorder proves composition, not reasoning or answer correctness.
3. Drive overlap/mutation scenarios against actual synthetic source: Read 10–30, request 20–50, mutate one line, rename/delete file, reuse path with different bytes, concurrent edit during snapshot. Verify only current, witnessed lines can be omitted and output remains within budget including metadata.
4. Crash before response, after pending persistence, after tool completion and before fence, and after fence. Disconnect SSE, return malformed/partial active context, remove a witness, change session ID, and compact at each possible transition boundary. Every uncertain case must retransmit. Force an attempted compaction while a source reply is outstanding; the runtime must reject/block it for the whole lease.
5. Only after the above boundaries pass, run a separately authorized paired model pilot in the already probed container isolation with identical native tool catalogs and external grading. Compare returned source bytes/tool calls, token usage, correctness and fallback reasons. Do not claim a speedup from token-count reduction alone or tune on hidden fixtures.

## Next implementation step

Extract source selection/rendering from legacy receipt mutation, then implement SourceSession in always-retransmit mode with synthetic local provider composition probes before enabling any omission.
