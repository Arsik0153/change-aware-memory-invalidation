# Independent audit of the first real edit pairs

Both Click cleanup and Requests proxy solutions pass their fixed acceptance
checks and canonical protected tests. Exported usage is complete and reconciled.
Requests' agent-side broad tests also show shared runtime environment
contamination. Failed commands and recovery remain charged. These are one-run
development observations, not evidence of a twofold improvement.

The reviewer inspected completed receipts, tool transcripts, actual production
diffs, and source/test change inventories. No model, build, test rerun, or
artifact copy was performed.

## Pinned observations

The unchanged protocol is `runs/rust-tools-real-20261209-protocol-v1/protocol.json`,
SHA-256 `34faa8f0c503ee57fd1b5f6a5659fb16c2a6724855204080befe00bdc48c9919`.
Its seal is valid. All 20 frozen helper pins match commit `48f52f4`; later working
changes are not assigned to these attempts. Raw attempts are under
`runs/rust-tools-real-20261209-pilot-v1`.

| Case and arm | Full seconds | Observed tokens | Requests | Canonical acceptance / tests |
| --- | ---: | ---: | ---: | ---: |
| Click, native | 61.670279 | 65,892 | 7 | 11 / 3 |
| Click, Rust | 48.479145 | 49,262 | 5 | 11 / 3 |
| Requests, native | 113.862954 | 115,285 | 10 | 9 / 4 |
| Requests, Rust | 99.672108 | 123,467 | 10 | 9 / 4 |

Click Rust/native ratios are **0.786102 time / 0.747617 tokens**.
Requests ratios are **0.875369 time / 1.070972 tokens**. All setup, model/tool,
diagnosis, retry, cleanup, and canonical grading costs stay in the full timer.
Nested phase timings are not added again or subtracted.

## Source, grading, and usage

Click changes one production file, `src/click/core.py`, and adds regression tests
to the existing context test module. Both solutions restore the current-context
stack while preserving cleanup propagation. No original context-test lines are
removed. Commands exit zero. The external canonical grader passes all 11
acceptance checks and all three collected/executed protected tests.

Requests changes only `src/requests/sessions.py` in production. Proposed tests
are recorded separately: a new test module for Rust and additions to an existing
module for native. No unrelated production/config changes are reported. Both
solutions copy the supplied proxy mapping before environment defaults can alter
it. External grading uses canonical upstream tests/configuration in the admitted
network-disabled, clean serving-proxy environment. Both pass nine acceptance
checks and four collected/executed protected tests, with zero skip/xfail/error.

For all four attempts, independent sums of normalized input, output, reasoning,
cache read, and cache write equal both session and result totals. Components are
present, finite, and nonnegative. Message IDs are unique, assistant requests are
complete, and pagination reaches an empty page. The API model/effort, runtime
images, public prompts, quality checks, and resource limits remain frozen.
Raw provider retries, billing, and exact tool-attributable tokens remain unknown.

## Requests environment confound

Both agent-side broad pytest commands exit **1**, despite the shell tool's
`completed` lifecycle state. Failures show inherited serving-control proxy
defaults, including lowercase `no_proxy=localhost,127.0.0.1,::1` and
`provider-proxy:8080`. Existing bypass/environment tests expected a different
controlled environment. The failing assertions are not the new caller-dict
ownership acceptance checks, and the affected utility implementation is unchanged.

Rust's first broad selection reports 6 failed, 242 passed, and 13 skipped. After
removing inherited lowercase `no_proxy`, the same selection reports 248 passed
and 13 skipped. Native reports 8 failed, 108 passed, and 12 skipped; after removing
proxy variables, the same selection reports 116 passed and 12 skipped. Both
traces preserve diagnosis and retry. Each records one failed command and zero
MCP lifecycle errors.

This is shared serving-control environment leakage into task-tool execution.
It adds unequal recovery work, so these costs describe the frozen contaminated
runtime rather than isolate a clean tool-treatment effect. Do not repair the
comparison by subtracting failure costs, replacing times, or overwriting trials.
A generic environment boundary correction requires new identities and validation
before new timed work. It should separate provider routing from tool-child
environment while preserving explicit environment choices in the command.

Six of sixteen scheduled arm-attempts are terminal at this stop boundary. The
last real navigation pair and eight tiny-control attempts remain unrun. They
are pending observations, not dropped failures or zero-cost successes. The
earlier [first-pair audit](audit-real-first-pair-v1.md) remains separate.
