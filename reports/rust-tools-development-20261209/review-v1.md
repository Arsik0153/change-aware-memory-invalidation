# Independent Rust tools review

Reviewed on 9 December 2026 before the first paired model pilot. The reviewer
inspected product source and ran a small direct stdio probe. The reviewer made
no product or harness edits, compiled nothing, and started no model requests.

## Reviewed artifact

- Product commit: `ba051e1b60e7b65d7f3129efa791a10b98a7b404`.
- Binary: `rust/code-tools/target/release/cami-code-tools`.
- Binary SHA-256: `383cada8590952ab74590fe05663f7b3e0c740ba25540ef762028e8b481caba5`.
- Source: `rust/code-tools/src/{main,tools,workspace,tests}.rs`, Cargo manifest,
  process test, `integrations/opencode/rust-tools.config.template.json`, and
  `integrations/opencode/RUST_TOOLS.md`.

## Checks actually performed

The probe launched the release binary against a temporary workspace. It used
JSON-RPC initialization, `notifications/initialized`, and real `tools/call`
requests. It created a separate outside directory for the symlink check.

| Check | Observed result |
| --- | --- |
| Dense adjacent search, 120 lines, `context=0`, `max_bytes=512` | Five pages. Each source line appeared exactly once. Every page's rendered text was at most 512 UTF-8 bytes. |
| Read through a symlink directory pointing outside the workspace | Tool error. Outside content was not returned. |
| Apply one exact replacement with the current full-file SHA-256 | Current file changed as requested. Response named the changed file. |
| Continue a search using its old cursor after that edit | Stale cursor error. |
| Apply using the old full-file SHA-256 | Stale edit error. Current source retained the line that the rejected edit targeted. |
| Process completion | Clean exit after stdin closed. |

Source inspection also checked descriptor-relative `openat` with `O_NOFOLLOW`,
all-file hash/inode revalidation before publication, staged-file cleanup, and
errors identifying paths that may have changed after partial publication.
Multi-file failure recovery was inspected in code and the engineer's focused
test. The reviewer did not inject a publication failure independently.

## Findings and corrections

The first search implementation merged adjacent matches into one result. Dense
matches could exceed the output budget even with zero context. The engineer
split merged windows at complete lines and added a regression check. The
independent five-page probe above checked the corrected binary.

The reviewer also identified three harness issues before the paired pilot:

- Native tool output appears in `state.content`. Counting only `state.output`
  lost its byte volume.
- Summing missing normalized usage fields as zero could accept incomplete usage.
- A later task needed a new idle timestamp and new assistant messages, so an old
  terminal session state could not complete the new turn.

The harness author corrected all three. The reviewer read the corrected output
selection, required-field validation, and prior-idle fence. These are inspection
results. The reviewer did not run the author's seven focused tests independently.
Disk admission was aligned with the manager's 5 GiB minimum before pilot freeze.

## Runtime smoke evidence

The reviewer inspected both earlier native smoke evidence directories:
`/tmp/cami-native-audit-smoke-0ovsx2pz/evidence` and
`/tmp/cami-native-audit-smoke-g_twync9/evidence`.

The first read was denied. Its answer did not match, and usage was marked
incomplete. Its 1,999 observed normalized tokens remain setup costs. The second
read completed, returned actual file content, and produced the matching answer.
Its two assistant messages reconciled with 1,977 observed normalized tokens.
The exported pagination included a terminal empty page. The exported `executed`
flag was false even for the completed native read. Tool execution must therefore
be assessed through actual state and content, not that flag alone.

## Readiness and limits

No practical blocker remained for a tiny paired diagnostic pilot at review time.
Actual Rust tool discovery and invocation inside OpenCode still needed the
pilot's runtime evidence. Direct MCP success alone does not establish that path.

The server requires quiescent external writers. It provides per-file rename,
not a multi-file crash transaction. The review does not certify hostile-race
security, arbitrary repositories, broad repair quality, or provider billing.
`max_bytes` bounds rendered text, not the complete JSON envelope or token usage.
Session exports do not certify hidden provider retries or exact tool-token
attribution. Source bytes and normalized session tokens are separate measures.

After the release build, no `rustc` process remained. RAM available was about
1.9 GiB, swap occupied 1.5 of 4 GiB, and disk free was about 21 GiB. No model or
build ran as part of this review. These checks establish correctness observations
and readiness for a small pilot. They establish no speed or token reduction.
