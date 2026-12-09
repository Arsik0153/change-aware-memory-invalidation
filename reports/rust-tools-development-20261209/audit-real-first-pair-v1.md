# Independent audit of the first real-code pair

Both Click navigation attempts pass quality, source preservation, operational
gates, and normalized usage reconciliation. Rust costs more time and tokens in
this pair. This is one disclosed development task with one run per arm. It
establishes no general efficacy or twofold improvement.

The reviewer inspected completed records only and started no model, build, test
rerun, or new attempt. Raw evidence remains unchanged.

## Identity and fairness

Protocol `runs/rust-tools-real-20261209-protocol-v1/protocol.json` has SHA-256
`34faa8f0c503ee57fd1b5f6a5659fb16c2a6724855204080befe00bdc48c9919`.
Its seal and current source pins match. Attempts are under
`runs/rust-tools-real-20261209-pilot-v1/realdev-click-color-route-v1-1-{rust,native}`.

Rust binary hash is `8841d43361a6ee4638992e4c554f0cd3c228f38450afc0100b801b2d99e5833f`.
The admitted Click image and actual serialized inventory proof match the frozen
protocol. Both image-specific configurations have 64 steps, 300-second timeout,
and 150,000 observed-token limit. The only configured difference is declared
replacement registration and removal of native read/grep/glob. User/system
prompts, model/effort, runtime, permissions, source, and other limits agree.

## Reproduced observations

| Quantity | Native | Rust |
| --- | ---: | ---: |
| Complete attempt seconds | 29.920072 | 34.023363 |
| Observed normalized tokens | 27,695 | 33,143 |
| Assistant requests | 5 | 5 |
| Completed tool calls | 10 | 5 |
| Agent interval seconds, secondary | 23.905633 | 23.530967 |
| Credential transfer seconds, charged | 1.616602 | 4.795870 |
| Startup seconds, nested phase | 1.782181 | 2.920222 |

Rust/native ratios are **1.137142 for full time** and **1.196714 for tokens**.
Auth/startup differences remain charged. Nested phase intervals are not added
again or substituted for the primary timer.

Every assistant usage component is present and nonnegative. Independent sums of
input/output/reasoning/cache-read/cache-write reproduce session and result totals.
Message IDs are unique, assistant requests are complete, and pagination reaches
an empty page. Both exports report `gpt-6.1-sol`, high effort, default tier.
There are no exported tool errors or nonzero shell exits. Hidden provider retries,
billing, and exact tool-attributable tokens remain unverified; attribution is null.

All 147 source-file hashes match the frozen Click inventory. Recorded modes and
link/input identity also pass the navigation guard. Actual mounts contain no
grader or references. Ordinary venv import provenance resolves Click inside
`/workspace/src/click`. External grading returns zero with 17 acceptance checks
and two collected/executed/passed protected tests, with no skip, xfail, or error.
The final structured answers pass; private expected answers are not repeated here.

Native batches ten tool calls into the same five assistant requests used by
Rust's five calls. Summed serialized content bytes are native 18,654 and Rust
17,659. Fewer calls or fewer output bytes therefore do not establish token or
workflow savings. These observations do not isolate causality.

## Continuation scope

Two of sixteen scheduled arm-attempts are terminal at this audit boundary.
The other fourteen are unrun, not zero-cost failures or omitted results. The
four real cases and four retained tiny controls remain declared. Do not pool
historical controls across binary/runtime versions or claim a combined result
from this partial matrix. No implementation blocker was found for continuing
the unchanged remaining real cases under the manager's separate authorization.
