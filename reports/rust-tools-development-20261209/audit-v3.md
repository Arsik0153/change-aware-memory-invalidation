# Independent audit of the complete v3 development matrix

All eight scheduled arm-attempts completed and passed the fixed offline quality
checks, operational gates, and normalized usage reconciliation. No exported tool
error or nonzero shell exit occurred. The twofold speed and token goal is not
met. This is one run per arm for four disclosed workflows sharing a tiny fixture.

The reviewer inspected transcripts, source snapshots, grading, configuration,
usage, pagination, cleanup, and identities. The reviewer started no model, build,
or new attempt and made no changes to raw evidence.

## Identity and profile

Protocol `runs/rust-tools-dev-20261209-protocol-v3/protocol.json` has SHA-256
`9c2bae5601801abac4551e2d1943efc71a9dc6d849b2a854fbdbf62289d1a7b2`.
Its seal and all 15 controller/helper pins match. Attempts are under
`runs/rust-tools-dev-20261209-pilot-v3`. The frozen Rust binary hash is
`71d87afe7efc66b5fd94ddba425b897d74fcf69b31c04f4973c2022430006655`.

The replacement profile binds the exact
[installed inventory proof](inventory-v3.json) through readiness hash
`0015d1c516985302abccf28e4bdd2cf641cc063320756d9385ce3ba2d76f6878`.
Both base configuration hashes agree with that proof. Native exposes seven
schemas; replacement exchanges read/grep/glob for the three Rust schemas and
retains execute/patch/shell/skill. Prompts, model/effort, HTTP transport,
permissions, initial source, image, mounts, and limits otherwise match.
Messages report `gpt-6.1-sol`, variant `high`, and default service tier.

## Reproduced results

| Workflow | Native seconds | Rust seconds | Native tokens | Rust tokens | Requests native/Rust |
| --- | ---: | ---: | ---: | ---: | ---: |
| Navigation | 14.223806 | 10.623409 | 13,230 | 7,082 | 4 / 2 |
| Bounded retry | 25.651083 | 26.350688 | 22,147 | 19,551 | 6 / 5 |
| Header redaction | 35.767594 | 59.012264 | 27,192 | 26,768 | 7 / 6 |
| Dirty followup, both turns | 38.332384 | 39.963036 | 30,766 | 39,838 | 8 / 8 |
| Total | 113.974867 | 135.949397 | 93,335 | 93,239 | 25 / 21 |

The preregistered median of task ratios is **1.034907 for time** and **0.933595
for tokens**. The different ratio of raw sums is **1.192802 for time** and
**0.998971 for tokens**. Both aggregations include every attempt. Neither supports
the 0.5 targets. There are too few repetitions for the protocol's confirmatory
gate; these disclosed tasks do not establish population efficacy.

For every attempt, summing assistant input, output, reasoning, cache read, and
cache write once reproduces session and result totals. Required normalized
fields are present and nonnegative. Message IDs are unique, assistant requests
are complete, and pagination reaches an empty page. Grade processes return zero.
Cleanup and state removal are recorded for all eight attempts.

## Behavioral observations

Navigation source matches the frozen inventory exactly. Retry changes `max` to
`min`. Redaction uses case-insensitive sensitive-name matching with original
keys preserved. The observed implementation/test changes match their tasks.
No original file is deleted. Native and Rust both run the documented unittest
command successfully in the coding workflows. The trusted worker retains its
Python import controls, while the OpenCode child environment removes inherited
`PYTHONSAFEPATH`; this correction is symmetric and frozen.

Dirty followup has two actual user turns and distinct idle completions in each
arm. Both first observe default 3000, then read the current default 4200 after
the trusted external mutation. Rust reads the new full-file hash and successfully
calls `code_apply` on three existing files using hashes from current reads.
The resulting code and fresh fixed grade pass. This supplies one live custom
editing/freshness example. The other coding workflows use native patch fallback.

Rust's dirty apply receipt is 6,111 serialized content bytes, including exact
replacements and fresh windows. That overhead stays charged. Fewer calls do not
guarantee fewer tokens. Cold startup also stays charged; in retry the slightly
faster Rust agent interval does not offset its longer startup.

The longest Rust header-redaction assistant interval is 29.899 seconds for the
response that invokes shell; the local shell runs for 0.233 seconds. Native's
corresponding interval is 2.813 seconds, with shell at 0.262 seconds. These are
nested observed intervals. They do not identify provider queueing, retries,
scheduling, or model computation. No interval is subtracted or treated as an
excluded outlier.

## Limits

The totals are normalized OpenCode observations, not certified raw provider
request coverage, billing, or exact tool-token attribution. Tool-token
attribution remains null. Synthetic inventory usage is separate from real model
costs. Sanitized transcripts can replace secret-shaped sample strings; actual
workspace source remains authoritative for checking the solution.

Changes in product behavior, available schemas, child environment, action choice,
and model/runtime variation prevent causal attribution from v1/v2 to v3.
One tiny fixture supplies no broad repository, language, large-file, workload,
or long-term amortization result. Preserve earlier failures and the
[stopped v2 matrix](audit-v2.md) when designing a wider development comparison.
