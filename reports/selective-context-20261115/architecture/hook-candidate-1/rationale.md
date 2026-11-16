# Problem

The existing Python selector already ranks task-relevant functions, neighboring source, tests, and configuration with an incremental parse cache. Its current retained-epoch API uses `seen`, `pending`, and explicit acknowledgement (`selective_context.py:55–89, 131–256`). That API cannot establish which text survives native compaction. The verified OpenCode 2.2.5 SDK now supplies an awaited provider-neutral `context` hook before native request encoding. The design must exploit that boundary while preserving native catalogs, IDs, opaque messages, and default v2 behavior.

# Usage (caller's view)

Install one absolute-path default-export plugin and add an exact session opt-in record; absent activation produces pass-through. Private profiles select plain, initial, working-set, or incremental modes while preserving model/tool/settings identity. The plugin awaits one private projector operation in `api.session.hook('context', ...)`. All three realistic call sites and both architectural sketches are in `sketches.md`; neither operator nor model coordinates a source query or acknowledges a delivery.

# Shape

Choose provider-neutral projection with a private SDK adapter, a pure source-coverage module, and the existing Python selector. The selector gains a full-source structured operation that reuses ranking and graph/index code without invoking retained-epoch suppression. This is boundary-discipline: parse SDK objects and Python JSON once, then use validated source intervals internally. The domain distinguishes `FullOrigin` from `Reference`; a reference cannot enter the coverage map. This is encode-lessons-in-structure: generated references cannot recursively justify erasure.

Each invocation inserts the immutable initial source before consulting its coverage and appends newly selected/changed full source after history. It derives line coverage from those present inserted packets and exact native Read results in this request. A full-source witness stays immutable through rewrite. Source equality uses path, coordinates, and exact content, so partially overlapping reads can share coverage while edits and moved lines retransmit. This is single-source-of-truth: actual retained text grants coverage, never a cache hit or dispatch event. Per-request projection and per-activation immutable source/cache identities avoid shared mutable delivery state, per separate-before-serializing-shared-state.

The interface is deep: one awaited callback hides activation, process execution, source provenance, overlap, compaction recovery, profitable rewriting, and audit. There are three meaningful ownership boundaries, not a chain of stage wrappers. Python remains the sole source of source-code and graph invariants. An added request codec registry would expand the public operating contract without helping that ownership.

# Synthesis decision

This runner selects A as its base and rejects B for shipped mutation. Adapt B's useful property—checking final wire input—as a free diagnostic recorder gate. Parent Arena synthesis remains to be completed.

# Tradeoffs accepted

- We accept repeated insertion of cached initial bytes in exchange for deriving delivery solely from this request and retaining a stable prefix.
- We accept uncompressed tiny or unfamiliar reads in exchange for exact source preservation and avoiding negative compression.
- We accept fresh Python snapshot selection per step in working-set mode in exchange for current source; incremental parsing is a separate ablation, not assumed speedup.
- We accept old and new full source coexisting with explicit snapshot identity in exchange for retaining truthful historical context.
- We accept source-only in-memory/persistent caches scoped to activation in exchange for no answer, reasoning, or patch caching.

# Alternatives considered

Provider-specific `model.request`/`http.request` JSON rewriting has a strong final-wire vantage but exposes a provider/schema lifecycle to installers and loses neutral tool provenance. Its depth is worse overall: it hides encoding while requiring version guards, duplicate-hook prevention, call-ID codec logic, and provider-specific insertion semantics. It remains useful as the recorder, without mutation.

A persistent delivery ledger hides a false promise behind a superficially small API. It would require callers to coordinate acknowledgements and compaction resets while still failing to prove retained text; actual request-local derivation makes that state unnecessary.

# Open questions and risks

- Does the free recorder prove request-only mutation, accepted injected-message placement, and unchanged tools/call IDs through actual native q.messages-to-wire serialization?
- Does the exact pinned Read grammar represent carriage returns, trailing newlines, Unicode, large output, and truncation consistently enough to enable rewriting rather than conservative pass-through?
- Can `options.truncation='disabled'` be proven both serialized and accepted by the isolated endpoint before admission, so downstream provider truncation cannot discard a witness after neutral projection?
- Do incremental selector CPU/process costs offset token savings on the intended workload when total elapsed time is measured independently?

These are implementation/measurement gates, not reasons to request a new approval checkpoint.

# Next implementation step

Build the isolated SDK adapter plus free recorder fixture proving native messages, tools, call IDs, instructions, and truncation behavior with pass-through first, then enable the pure line-coverage projection.
