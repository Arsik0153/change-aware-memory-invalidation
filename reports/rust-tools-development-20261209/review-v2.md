# Independent v0.2.0 readiness review

No practical blocker remained for a tiny diagnostic pair after the path and
rendering changes. This review establishes no speed or token reduction.
The [negative first pair](pair-v1-audit.md) remains unchanged.

The reviewer inspected the v0.2.0 source changes and directly launched its
release binary over stdio MCP. No compilation or model request was started.
The binary SHA-256 was
`11417ee614b52badcf457566f699e54bc214a357aed37a09c478dec4cb27ac0b`.
Initialization reported version `0.2.0`.

The direct probe used a temporary workspace and a separate outside directory:

- The v1 argument shape, `queries: ["timeout"]`, `paths: [absolute_root]`,
  `max_results: 50`, `max_bytes: 18000`, and `context: 2`, now returned source.
- Explicit outside-root and symlink search prefixes returned errors.
- An absolute in-root read returned source with a workspace-relative header.
- Outside-root and symlink reads returned errors.
- Quotes and newlines appeared literally after MCP transport decoding.
  The final `[cami {...}]` footer parsed as JSON with total one and null continuation.
- The process exited cleanly after stdin closed.

Source inspection confirmed component-based absolute-prefix handling, rejection
of parent traversal, descriptor checks for explicit search prefixes, normalized
read/apply paths, and duplicate edit-alias rejection. The dynamic footer retains
continuation, counts, skipped-file diagnostics, and publication limits. Full
file hashes remain in source headers. The reviewer did not repeat the engineer's
15 focused checks or the earlier publication-failure checks.

The same quiescent-writer and per-file publication limits still apply. The footer
and schemas have a model-visible cost. Less JSON escaping does not itself prove
provider-token savings. A fresh frozen v2 comparison is required before assigning
new performance numbers to this binary.

After the release build and probe, RAM available was about 1.8 GiB, occupied swap
was 1.5 of 4 GiB, and disk free was about 21 GiB. No model or build ran in this
independent review.
