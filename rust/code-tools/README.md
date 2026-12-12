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

The opt-in `--profile fast` exposes only `code_get`. Its optional `names`, `queries` and `files` selectors combine static Python definitions/support, generic literal windows, and exact direct ranges in one acquisition plan. Shared `paths`, `max_bytes` and `cursor` keep requests small; native shell/patch/edit perform other operations. Independent literal acquisition survives unresolved names. Fast-only shorter completeness headers preserve exact source, SHA, byte ranges, explicit omissions and page-local deduplication. All other profiles retain their catalogs and formats.

`src/fast_tests.rs`, the internal quota tests, and the fast stdio process test cover selector composition, truthful per-chunk query provenance, source freshness, byte reconstruction, scope/scan/render guards, zero/incomplete outcomes and rejection of unlisted mutation tools. The descriptor scan budget includes skipped binary bodies; direct output is capped incrementally and line counts are cached per source observation.

Fast V3 adds exact Python declaration-name expansion and bounded static references to literal queries while retaining every original literal hit/context window. Per-selector scheduling precedes alternatives; paths-only calls list ignored-aware, rooted filenames without reading bodies. No input fields or mutation tools are added. Parser/candidate/expansion/reference caps and fallback markers are explicit, and old fast cursors are invalidated by the rule revision.

Fast also accepts `intent`, an explicit 1–4096 character description exclusive with `names`, `queries` and `files`. This performs bounded deterministic lexical ranking over current scoped files: identifier pieces, modest inflection variants, Unicode features and workspace term frequencies. It returns candidate Python definitions, exact windows for other languages/oversize/fallbacks, then optional static caller/test evidence. It does not infer semantic equivalence, translate languages or promise exhaustive retrieval. Source/header format and all non-intent behavior remain unchanged. See the integration documentation for ranking/resource limits and permission/instruction limitations.

The MCP action uses its own coarse tool permission and Rust workspace boundary. It does not implement native per-file Read permissions or native nested-AGENTS instruction loading; native shell/edit/patch authorization and existing profiles stay unchanged. See the integration contract before enabling the template. These limitations are not claims of native permission equivalence.
