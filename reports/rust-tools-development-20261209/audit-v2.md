# Independent audit of the stopped v2 development pilot

Six of eight scheduled arm-attempts completed. All six pass the retained fixed
quality checks and reconcile their normalized OpenCode usage. The manager
stopped before the dirty-followup pair after repeated test-environment failures.
Those two attempts remain unrun. The twofold speed and token goal is not met.

The reviewer inspected transcripts, source snapshots, grading, configuration,
usage, pagination, cleanup, and frozen identities. No model or build was started
by the reviewer. This audit leaves the v1 attempts and all v2 raw records intact.

## Frozen evidence

- Protocol: `runs/rust-tools-dev-20261209-protocol-v2/protocol.json`.
- Protocol SHA-256: `50122650f90c05acac4bf4fb95c9422b1df69c3d198161c30ac73a41be6ccf35`.
- Attempts: `runs/rust-tools-dev-20261209-pilot-v2`.
- Stop receipt: `runs/rust-tools-dev-20261209-pilot-v2/STOPPED.json`. It names all
  six terminal attempts, the two unrun IDs, and the child-environment reason.
- Rust v0.2.0 binary SHA-256: `11417ee614b52badcf457566f699e54bc214a357aed37a09c478dec4cb27ac0b`.
- OpenCode binary SHA-256: `8d060e1d2fbb9bb44cf09ae6ed1f3f6a7cff070b5227e2f90970132b23a92050`.
- Image: `sha256:1542d214d3c026401091e1f7ee3c9eeec4f44105d4a4dd13dc7a14b9dc0585ba`.

The protocol seal is valid. All 14 frozen controller/helper hashes match Git
objects at both `41181bd` and `35c06d5`. Subsequent worktree corrections do not
change the code identity attributed to this pilot. The local run directories
contain raw evidence; this Markdown receipt does not bundle them.

## Independently reproduced outcomes

Each completed task has one run per arm. Ratios divide Rust by native.

| Task | Native seconds | Rust seconds | Time ratio | Native tokens | Rust tokens | Token ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Navigation | 14.495155 | 10.596349 | 0.731027 | 13,299 | 7,843 | 0.589744 |
| Bounded retry | 26.989853 | 28.168003 | 1.043652 | 22,984 | 27,640 | 1.202576 |
| Header redaction | 40.872586 | 37.520058 | 0.917976 | 32,244 | 35,999 | 1.116456 |
| Completed subtotal | 82.357594 | 76.284410 | 0.926258 | 68,527 | 71,482 | 1.043122 |

The subtotal covers only completed tasks. It is not the fixed complete-protocol
estimator. The missing dirty-followup pair cannot be filled with zero cost or
omitted to claim protocol success. No completed pair reaches 0.5 on both metrics.

Assistant requests are native/Rust 4/2 for navigation, 6/6 for retry, and 8/7 for
redaction. The completed subtotal is 18/15. Fixed offline graders return zero
and quality true in every attempt. Inspection confirms unchanged navigation
source, the `max` to `min` retry correction, and case-insensitive sensitive-header
matching while preserving original keys. Only the expected implementation/test
files changed, with a new logging test in each redaction solution. No fixture
file was deleted. These small authored checks establish no general quality
equivalence across repositories or tasks.

## Usage and fairness

The reviewer independently summed each assistant message's input, output,
reasoning, cache-read, and cache-write fields once. Every result equals its
session export and reported observed-token total. The required normalized fields
are present and nonnegative. Assistant messages are complete, message IDs are
unique, and message pagination ends with an empty page in each attempt.

User/system prompts, model/effort, HTTP transport, permissions, initial source,
image, mounts, and resource limits agree across arms. The only configured
difference is Rust MCP registration with three extra tool schemas. All messages
report `gpt-6.1-sol`, variant `high`; all exported provider tiers are `default`.
Both arms can batch native calls. Native tools remain available to Rust.

The observations include failed actions and native fallback. They are full
normalized session totals, not exact tool-attributable provider tokens. Raw
serialized provider schemas/context spans, hidden backend retries, billing, and
provider weights remain unverified. Tool-token attribution stays null.

The complete attempt time includes setup, model/tools, cleanup, grading, and
result publication. Image/binary build and study-network setup are separate
protocol costs. Nested phase timings must not be added again. A shared host and
the equal one-CPU container limit constrain interpretation of local timing.

## What actually happened

Navigation uses one successful `code_tools_code_find` and answers from its five
literal source windows. The footer reports five results, no continuation, and
zero skipped files. Native uses directory read, grep, and three file reads.
Both produce the expected `request=3000;batch=1500` answer.

The live v2 search omits `paths` entirely. It does not exercise absolute-root
normalization. A [separate direct probe](review-v2.md) verifies that correction.
The absence of v1's rejection is real, but the v1-to-v2 timing difference cannot
be assigned solely to path normalization. Rendering, chosen calls, caching, and
ordinary model/runtime variation also differ. Both arms record 1,728 summed
tool-output JSON bytes in this navigation pair. Fewer model rounds accompany
the token saving; lower total output bytes do not explain this particular pair.

Retry uses successful Rust find/read followed by native patch and shell.
Redaction uses two successful Rust find calls, one read, native patch, and shell.
The Rust redaction path also lists all 12 files with full hashes and reads six
files. No `code_apply` call occurs anywhere in this pilot. The two coding tasks
therefore establish no live model evidence for the custom editing tool.

All four coding attempts first run the README's unittest command and receive
`ModuleNotFoundError: No module named 'dispatch'`. Each then adds
`PYTHONPATH=/workspace` and succeeds. The runtime sets `PYTHONSAFEPATH=1`, while
the fixture's README command assumes the working directory is importable.
This is symmetric test-environment friction, separate from the requested fixes.
Shell tool state is `completed` for these failures, but native metadata records
exit 1 followed by exit 0. All failed outputs, retries, tokens, and time remain
charged. Future child-environment corrections need a fresh protocol.

## Scope and next admission

Three related authored tasks sharing one tiny fixture and one run per arm cannot
establish a population speedup. The stopped experiment supplies no live dirty
followup, warm freshness, repeated-task amortization, or custom-apply result.
The navigation saving does not generalize even to the retry task in this set.

Preserve the negative [v1 pair](pair-v1-audit.md), this mixed v2 result, and all
setup failures. Verify a corrected child test environment without a model before
freezing another comparison. New source/runtime/algorithm changes require new
identities and evidence. This audit authorizes no new model calls itself.
