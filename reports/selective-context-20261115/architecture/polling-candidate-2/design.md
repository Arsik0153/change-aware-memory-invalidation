# Worker-owned source context through the existing Shell tool

## Problem

CAMI already selects bounded source packets and caches parsing, but `selective_context.retrieve()` identifies seen fragments by an entire `path:first-last` hash. Its explicit acknowledgement is a caller assertion; it is not proof of OpenCode retention or consumption. `run_task.forward()` creates a fresh session and polls timeline messages. Continuous omission therefore needs a new opt-in boundary with one delivery-state owner, authoritative retained-context reads and a runtime lease. Native Read remains unchanged. Legacy/v2 and their fresh-session behavior stay unchanged.

Grounding: `selective_context.py:131-255` owns selection, pending receipts, snapshot consistency and formatting; `run_task.py:124-258` observes assistant/tool changes but does not reconcile retained context; `container_session.configuration()` fixes `compaction.auto=false`; `container_worker.py` privately creates/prompts/stops a service and owns manual transitions. The checked OpenCode contract supplies retained messages and stable identities, not an atomic provider-input lease. `native_read_evidence.py` counts observed bytes for measurement; it should not become the suppression ledger.

## Usage (caller's view)

The private worker opts in before its first prompt. It owns `SourceSession` for the lifetime of that conversation. Runtime-binding details and local authentication remain private; the agent receives only the source CLI instruction and its own source text.

```python
# Call site 1: private worker; sketch, not executable API additions.
with SourceSession.attach_owned(private_binding_path, workspace, state_dir) as source:
    source.prompt(task_text, initial_query=task_text, budget=1800)
    # source.prompt owns private prompt admission and the no-compaction lease
    # until the complete assistant/tool run is idle. Existing worker polls remain.
```

```sh
# Call site 2: assistant uses its EXISTING Shell tool after navigation or edits.
cami-source 'add validation around parse_config' --budget 1800
# Source excerpts or exact retained-range references; native tools stay available.
# No epoch, session id, receipt id, acknowledgement, URL or authentication flag.
```

```python
# Call site 3: explicit next user task in the SAME private conversation.
source.prompt(next_task, initial_query=next_task, budget=1800)
# The controller first reconciles context. A new conversation gets a new owner.
# An unavailable lease causes a complete fresh packet, never optimistic omission.
```

The CLI accepts a query and budget only. It connects to a narrow worker-owned local endpoint, whose location is fixed in this private runtime. It cannot change bindings, acknowledge delivery, compact, switch sessions, inspect arbitrary files or invoke service APIs. A missing endpoint uses a fresh stateless source packet if local source access is available; it never imports prior delivery state.

## Shape

**A. Native-shell controller, recommended.** One `source_session.py` module owns the private runtime binding, lifecycle lease, source-delivery ledger, retained-context parser and CLI endpoint. The worker embeds it; the CLI is a small request/reply mode of that same module. `source.prompt()` admits prompts through the already-private service and holds the runtime guarantee until the assistant/tool run becomes idle. On-demand requests arrive through the existing Shell tool and are serialized inside that owner. `selective_context.py` retains ranking, bounded rendering and incremental parsing, with a narrow stateless delivery mode taking verified coverage. CLI output is reconciled from the completed Shell tool result, not trusted because its generation succeeded. This is a deep interface: callers supply a query, and the module hides identity, fences, interval splitting, packet matching, recovery and fail-open retransmission. The worker must not separately write source receipts.

**B. Dedicated MCP source tool, structurally distinct alternative.** A runtime-owned MCP server exposes `source_context(query, budget)` and owns the same ledger, while the worker controls prompt admission through a private side channel. MCP tool-call identities directly associate output with receipts and remove Shell-output parsing, piping and wrapping uncertainty. Native reads still need retained-context parsing, consumption fences and the same runtime lease. An MCP completion still does not prove consumption. Adding this tool changes the model catalog and paired-arm treatment; keeping two independent ledgers would also split ownership. Its material benefit is receipt provenance for generated packets, not retention correctness. Use this shape only if the Shell output contract cannot verify a useful bounded packet without ambiguity. Do not ship both front ends as interchangeable production paths.

Shared source-span/packet value types stay in the existing source helper; the owner imports them, and the helper never imports the controller. Retention/fence types remain private to the controller, avoiding circular imports or competing coverage owners. The selected shape keeps three code locations on the main path: worker/adapter → `source_session.py` → `selective_context.py`. The CLI and runtime endpoint belong in `source_session.py`, avoiding a daemon framework. The existing private worker remains the lifecycle owner; `source_session.py` is its single source-delivery owner. The narrow new path in `run_task.py` is an explicit continuous opt-in using this same owner, and cannot mint ownership for the ordinary shared-host service.

### Data and dominant reads

The ledger key is `(workspace identity, service lifetime, session id, retention generation)`. Persist only source blob identities, line interval metadata, receipt/packet hashes, tool/message ids, fence ids and source-bound check receipts. No source text, answers, patches or reasoning are stored in source state. Parsing caches retain their existing separate ownership and behavior.

A receipt references `(path, complete-file SHA256, first, last, line-content hashes)`, exact delivered-output hash and its delivery origin. For each reconciliation, derive interval coverage from currently retained, verified, fenced receipts. Do not persist a second independent `seen` set. Adjacent/overlapping intervals union only within the same path and file version; keep provenance so disappearance of one tool result cannot leave union coverage behind. Whole-file hashing deliberately invalidates coverage after any edit, even when a different region remains unchanged. This is conservative and keeps coordinate remapping out of scope.

For a native receipt covering lines 10–20, a requested excerpt 15–25 renders a retained reference for 15–20 and actual source for 21–25. The output states the source version and range. Group contiguous gaps and keep visible gaps; never concatenate code across undisclosed omissions. Losing a receipt recomputes coverage from the remaining proofs. Changing the file SHA drops all old-version coverage. Requesting after an unconsumed tool completion returns source again. Reconciliation repeated twice produces the same ledger.

### What authorizes omission

A retained source interval is eligible only when all of these hold:

1. A live private-runtime lease binds the current service process/config, workspace, session and generation; auto-compaction is verified off, and this owner exclusively gates prompt admission and manual retention transitions. The guarantee lasts through the assistant request that consumes this reply. A binding file or prior process identity alone is insufficient.
2. A successful authoritative `GET .../context` returned a complete supported retained-context representation. Timeline/SSE can assist diagnostics, but cannot substitute for it. Unknown schemas, partial export, missing identities or an uncertain generation produce zero reusable coverage.
3. The exact originating message and completed tool result are still retained. Native `read` input/path/range and output must agree with a workspace snapshot and a strict versioned parser for the observed `Read file ... / numbered lines` format. Reject unknown wrappers, ellipses, noncontiguous line numbers, invalid encodings, ambiguous newline transformations and truncation. Never infer coverage from arbitrary `cat`, `rg`, `sed`, path mentions or a prior full-file read. The CLI's own exact bounded stdout is recognized only by its packet marker/hash and matching pending payload receipt; arbitrary Shell output receives no credit.
4. There is a distinct later retained assistant request with `time.created > tool.time.completed` and the supported retained-context order agrees. Ties, missing timestamps, retries/errors whose provider admission cannot be established, and ambiguous order get no credit. `executed:false` neither grants nor independently revokes credit. A fence establishes a later request, not semantic understanding.
5. The requested source version still matches the receipt; the source helper verifies its snapshot again before returning the packet.

Initial packet delivery is also pending: its exact user-message envelope must be found in retained context, with a subsequent retained assistant request. If the installed user-message representation cannot verify that envelope, initial-packet coverage stays unacknowledged. Never acknowledge it just before or after `POST /prompt`.

The owner holds a run lease from reconciliation and prompt admission until the run is idle, including all source-CLI responses and subsequent tool-consumption requests. Manual compaction, session/model/location changes and control transfer are allowed only at idle and revoke the generation before a transition. On-demand output cannot carry a short lease that expires when the CLI exits. A lock around a context GET would not solve the race. An unexpected transition or loss of owner proof interrupts further admission, invalidates coverage and requires a fresh generation; a crash closes the endpoint and future requests retransmit.

Provider context composition is a separate requirement. `compaction.auto=false` proves only an application retention barrier. Until experiments or installed implementation establish that a verified retained tool result is present and untruncated in the actual later provider request within a supported bound, the runtime capability is `observe_only` and CAMI transmits full excerpts. The protocol must represent this distinction explicitly; never relabel active-history retention as provider-visible retention. The strict path can be enabled for the verified bounded profile only, with a conservative headroom ceiling and stop/restart before it is exceeded. Token accounting alone is not proof of the bound.

## Synthesis decision

Candidate-local recommendation: select A. It preserves the native catalog and concentrates state in one module. Retain B as an explicit fallback design decision if Shell output association fails boundary probes; do not hide that failure behind weaker receipts. Arena synthesis remains the parent's decision.

## Tradeoffs accepted

- We accept retransmission after any file edit in exchange for avoiding uncertain line remapping.
- We accept no receipt credit for arbitrary Shell reads in exchange for exact provenance.
- We accept occasional duplicated packets from concurrent or not-yet-fenced tool calls in exchange for never acknowledging tool completion as consumption.
- We accept observe-only/full packets on shared services and uncertain runtime versions in exchange for a strict opt-in guarantee.
- We accept one narrow local request endpoint in exchange for keeping credentials, state writes and lifecycle policy out of model commands.

## Alternatives considered

MCP hides output association better, but exposes a new catalog capability and an extra session/lifecycle association boundary while leaving the hard retention issue unchanged. An autonomous CLI that directly reads service credentials and writes its own epoch state exposes lifecycle coordination to each process and cannot hold a next-request lease. Expanding the existing `ack` command would hide little and make omission depend on caller discipline; the controlled path has no user-callable acknowledgement.

## Open questions and risks

- Can the installed provider request builder be inspected or probed with an authored local fake provider to prove exact message/tool-result inclusion and truncation behavior without a real model call? This gates strict suppression; an echo/recall task alone cannot prove it.
- Can the private runtime prove exclusive retention control for the whole run, including service authentication and administrative endpoints? If the current isolation only relies on instructions to avoid `/state`, do not claim that as an enforced hostile-agent boundary; either establish the required trusted-runtime threat model or strengthen process/credential separation first.
- Does the exact Shell output contract permit bounded marker/hash matching after OpenCode wrapping and truncation? If not, packet receipts remain pending, or adopt B with the same catalog in paired arms.
- Does the initial prompt envelope have a verifiable retained user-message shape? If not, retransmit initial-source excerpts on later demand.

These are evidence gates, not permission requests or reasons to silently drop guarantees.

## Next implementation step

Build the module's pure retained-context-to-versioned-coverage reconciler and authored deterministic probes, leaving runtime capability at `observe_only` until the lease and provider-composition boundaries are proved.
