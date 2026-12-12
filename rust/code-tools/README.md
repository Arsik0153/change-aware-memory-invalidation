# cami-code-tools

Bounded stdio MCP code tools for OpenCode. See the [integration and contracts](../../integrations/opencode/RUST_TOOLS.md) for configuration, supported profiles, rendering, security and measurement limits.

Build and test on Linux with Rust 1.75 or later:

```sh
CARGO_BUILD_JOBS=1 cargo test --locked --offline --manifest-path rust/code-tools/Cargo.toml
CARGO_BUILD_JOBS=1 cargo build --release --locked --offline --manifest-path rust/code-tools/Cargo.toml
```

In the context and working-set profiles, literal `code_read` batches preserve exact UTF-8 bytes and complete physical lines, with raw byte-chunk fallback. Ordinary missing paths produce indexed `status=not_found` item records alongside usable source. Security, content, argument and stale-hash failures remain fatal. Compatibility-profile reads keep their existing behavior.

Missing records and explicit line targets precede unbounded whole-file reads. Mixed batches share residual page capacity without dropping source. Every multi-file chunk identifies its original zero-based request index. The footer exposes deferred request indexes and missing-item counts; unchanged arguments plus continuation recover all deferred source and metadata. Cursors bind present/missing observations and the complete rendering plan. Single successful reads keep their existing text format.

These contracts are covered by `src/compact_read_tests.rs` and the existing compact-renderer and stdio tests. Tests establish behavior, not an OpenCode latency or token improvement.

The opt-in `--profile fast` exposes one tool, `code_get`. Start with a behavioral description in `intent`, optionally scoped by `paths`. The server ranks lexical overlap across current source files, returning up to four primary candidates and bounded static Python support. It marks ambiguity, skipped sources, partial windows, deferred evidence and unresolved bindings. The OpenCode model can phrase the description in the repository's language. The server has no translation or semantic matching service.

When a clear leading Python implementation has a statically resolved test call, the first intent page can stop after the implementation and one complete test with its call and binding evidence. This shows a source relationship only. It does not establish test collection, execution or coverage. Long definitions can retain their decorated header and a separate matching window. Check the full bounds, gaps and omission markers before editing.

When no direct test is found, a search can show the full leading definition and up to three `deferred` pointers in primary order. Each pointer gives a role, JSON-quoted path and inclusive lines. A `test_hypothesis` is based on naming alone. Pointers require completed scans, a clear lead and a smaller displayed first page including the footer and cursor. Known ranking exclusions can still leave `selection_complete=false`.

Retained callers, imports and links between primary candidates keep ordinary pagination so pointers cannot displace them. A single same-file helper outside the primary spans can follow independent alternatives on a later page. Its call site can repeat there. The first alternative must outweigh that repeat and the pointers together.

Only `deferred_results` counts collected units available through the continuation. Excluded primaries (`filtered_candidates`), omitted links (`references.omitted`, also reported as `references.deferred`), clipped support blocks (`references.clipped`) and incomplete scans indicate limits of the search. Use a narrower intent or `files` with `expected_sha256` for additional source.

On small intent pages, `reason=line_budget` marks a hit whose line could only be identified by its coordinates. Shortlisted records whose metadata cannot fit count toward `fallbacks.metadata_budget` and still influence ranking and ambiguity. If every shortlisted record fails this way, `get.intent.rescue` can report a second selection from already scored, renderable alternatives. The original diagnostics remain, selection stays incomplete and the retry cannot create a pair. Later links to a paired test keep their own coordinates and mark a withheld copy of the test with `reason=paired_test`. Body IDs are local to each page.

Use `paths` alone to list files, `files` for exact ranges and raw pages, and `names` for known Python exports. A single-page listing can group siblings. Concatenate the decoded `prefix` with each entry in `names` to recover exact paths. Listings never read source bodies.

The experimental literal selector is retired. Native shell, patch and edit retain their usual roles. Source pages carry full paths and SHA-256 hashes, exact physical source spans and explicit completeness. Overlapping reads share a page-local body and preserve all request indexes. Cursors bind arguments, observations, ordering and position. See the [integration contract](../../integrations/opencode/RUST_TOOLS.md#fast-acquisition-profile) for bounds and fallback behavior.

The MCP action uses its own coarse tool permission and Rust workspace boundary. It does not implement native per-file Read permissions or native nested-AGENTS instruction loading; native shell/edit/patch authorization and existing profiles stay unchanged. See the integration contract before enabling the template. These limitations are not claims of native permission equivalence.
