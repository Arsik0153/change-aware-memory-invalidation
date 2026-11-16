# Smallest milestone and evidence gates

Design-only package: no controls, hidden fixtures, credentials, model sessions, or repository changes were used.

Milestone 1 supports shared-service opt-in, full initial packet insertion, and exact whole-result/partial-overlap native Read dedup against earlier full roots. It leaves fresh appended-source dedup as ordinary full source until the same-request evidence checks pass. The pure projector still uses line keys from day one; no future fragment-key migration is needed. Unknown text is always pass-through.

Milestone 2 appends current selected changes each step; milestone 3 independently enables incremental parse-cache reuse. Failures of selector/parser/schema validation increment operational failure counters and use original native context. Counters distinguish disabled, refused, selector failure, no confident source match, no profitable duplicate, and successful source projection. Do not label fallback requests as effective CAMI.

The free actual-native recorder must cover, without external transmission:

| Case | Required observation |
| --- | --- |
| Plain/default | Exact equivalent native catalog, IDs, user task input, instructions, and options |
| Initial injection | Selected full source appears in actual authored wire input before any dedup depends on it |
| Native duplicate | Repeated source disappears only where a full witness is present in the same final wire input |
| Compaction-like removal | Removing a previous native full origin causes a surviving duplicate to be emitted fully; removing a previous refresh never relies on a delivery bit |
| Initial packet removed | Cached initial bytes are actually reinserted before native dedup; a cache hit alone does not suppress native text |
| Overlap | 1–20 then 12–30 retains 1–20 and 21–30 with an explicit repeat interval |
| Changed content/path/coordinates | Changed key emits full corresponding source, including old/new versions at identical coordinates |
| Multiple tool calls | Every tool_call_id/call_id, call order, tool name, and result envelope remains intact |
| Unicode/empty/tiny/large | Exact content preservation; no normalization; profitable-only replacement; no unbounded receipts |
| Truncated/unknown/nontext/error | Byte-equivalent pass-through of the unfamiliar result |
| Shell/user text resembling Read | No rewriting or origin registration |
| Generated references | No reference-only packet can become an origin in a later projection |
| Re-entry/concurrency | Invocation-owned coverage and audit; no duplicate-delivery state; same activation initial source is immutable |
| Selector error | Original context survives; failure is counted and excluded from successful-mechanism claims |
| Provider truncation | Disabled option is visible on wire and accepted by the isolated endpoint before relying on witness retention |

A recorder proves input construction, not endpoint behavior or model usefulness. Isolated real-model admission follows only after free controls pass and the truncation contract is established. Report request tokens, complete elapsed time, errors, and source/graph correctness separately; token reduction alone does not establish a speedup.

# Red-flag screen

- Shallow module: avoided by a single callback operation that owns complete projection policy.
- Information leakage: SDK/wire objects are private adapters; structured Python source contract carries source facts, not provider fields.
- Temporal decomposition: modules own SDK execution, source-coverage semantics, and existing Python selection rather than load/validate/save stages.
- Pass-through wrappers: no module added merely to forward an existing call.
- Split ownership: Python owns graph/index and parse artifacts; invocation owns coverage; activation owns immutable initial bytes.
- Two mutation paths: rejected. The HTTP path is diagnostic only.
- Importable internals: package exports only default plugin; projector files are packaged internals.
- Hand-synced lists: activation registry is the only enabled-session authority; tool catalog is inherited unchanged rather than copied.
