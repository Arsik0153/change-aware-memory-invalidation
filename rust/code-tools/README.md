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
