# Independent v0.3.0 readiness review

No practical blocker remained in the inspected source or direct MCP probe for
the proposed bounded context rule. The installed OpenCode exposure check below
also confirms the replacement inventory. This review establishes no speed,
token, or quality improvement and authorizes no model calls.

The reviewer inspected the v0.3.0 changes and launched the final release binary
directly over stdio MCP. No compilation or model request was started.
Initialization reported version `0.3.0`. Binary SHA-256:
`71d87afe7efc66b5fd94ddba425b897d74fcf69b31c04f4973c2022430006655`.

## Source review

The small-file rule applies only to files already matching a query. Its constants
do not inspect task names or query meaning. A file must be at most 2,048 bytes,
fit the requested page with its header, and stay within the global additional
source allowance. The allowance is `min(4096, max_bytes / 2)` for the full sorted
result set. Continuation regenerates that set before applying its offset, so
each page cannot obtain a fresh allowance. Empty-query file listing is unchanged.

Merged spans do not overlap, so the extra-byte calculation does not double-count
covered source. `complete_file` requires the entire file in that window. `eof`
requires reaching its last source byte. Empty source has zero physical lines.
Raw chunks use the same completeness conditions. Cursor keys include the server
version, context-rule identity, thresholds, and rendering reservations.

The replacement template excludes exactly `opencode.tool.read`,
`opencode.tool.grep`, and `opencode.tool.glob`. It retains shell, patch, edit,
and the three Rust tools by configuration. Source inspection alone does not
prove the installed OpenCode registry applies these exclusions.

## Direct final-binary checks

The reviewer used a temporary workspace with ten matching files and one
nonmatching file. Search used `context=0`, `max_bytes=1024`, and `max_results=1`.

| Check | Observed result |
| --- | --- |
| Matching files across continuation | Ten pages. Every matching file appeared exactly once. |
| Global expansion allowance | Two files expanded. Additional source was 428 bytes across all pages, below the 512-byte allowance. |
| Page body budget | Every rendered source-window body fit 1,024 UTF-8 bytes. The separately declared metadata footer was excluded. |
| Nonmatching input | Its source was not included. |
| File above the small-file threshold | Matching head remained partial with `eof=false`. |
| Explicit final-line read | `complete_file=false`, `eof=true`, and correct physical line count. |
| Raw continuation at 512 bytes | Reconstructed the complete ASCII source exactly from declared byte ranges. Only the last chunk reported EOF. |
| Old-style cursor | A cursor using the v2 argument-only key was rejected. |
| Empty source | `complete_file=true`, `eof=true`, `file_lines=0`. |
| Process completion | Clean exit after stdin closed. |

The reviewer did not repeat the engineer's 19 focused checks. No new hostile-race,
publication-failure, or provider behavior claim follows from these probes.
The prior workspace confinement and quiescent-writer limits still apply.

## Installed OpenCode inventory

The reviewer inspected the saved actual serialized request from each profile in
`runs/rust-tools-dev-20261209-inventory-v3b`. The
[inventory receipt](inventory-v3.json) binds the image, both binaries, and base
configuration hashes. Its small evidence archive SHA-256 also matches.

Native exposes seven tool schemas: `execute`, `glob`, `grep`, `patch`, `read`,
`shell`, and `skill`. Replacement exposes seven: the three `code_tools_code_*`
schemas plus `execute`, `patch`, `shell`, and `skill`. The native read/grep/glob
schemas are absent. This checks actual wire exposure, not permission denial.

The proof uses a local synthetic Responses provider with network disabled and
no real model or credentials. Its synthetic usage is not performance evidence.
The first probe completed the schema assertions but failed while writing final
metadata. That failure and the corrected fresh probe remain in the archive.

The fixed rule can add useful source and can also add model-visible bytes.
Schemas, full hashes, completeness markers, footer, continuation, and native
fallback all retain a measurable cost. Future comparisons must preserve the
[stopped v2 result](audit-v2.md) and use new frozen identities.
