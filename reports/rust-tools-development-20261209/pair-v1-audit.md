# Independent audit of the first development pair

The first pair is operationally complete within the recorded OpenCode telemetry.
Both answers pass the narrow navigation check. The Rust arm costs more time and
observed tokens in this pair. This is one authored development task with one
run per arm. It establishes no general speed, token, or quality result.

The reviewer inspected transcripts, source inventories, grading records,
configuration, usage, pagination, and cleanup records. The reviewer started no
model, build, or new paired attempt. The original attempts remain unchanged.

## Evidence identity

- Protocol: `runs/rust-tools-dev-20261209-protocol-v1/protocol.json`.
- Protocol SHA-256: `869c386b9c937aa8a66047d5115d016bbf74defe9fcaf2a1b960f4971bb810db`.
- Attempts: `runs/rust-tools-dev-20261209-pilot-v1/navigate-1-{rust,native}`.
- Rust transcript SHA-256: `6e78778e4ab863cecd715c89560cbcca87c68d4aeebe4951fc6762232e6a1571`.
- Native transcript SHA-256: `607844259e02a3211b99daccc77bf891d0b3bd3f0bc5951def067a8e05df392b`.
- Rust binary SHA-256: `383cada8590952ab74590fe05663f7b3e0c740ba25540ef762028e8b481caba5`.
- OpenCode binary SHA-256: `8d060e1d2fbb9bb44cf09ae6ed1f3f6a7cff070b5227e2f90970132b23a92050`.

The protocol seal and all controller/helper pins matched at audit time. Both
current binaries also matched their frozen hashes. The local run directories
contain raw evidence; this Markdown receipt does not bundle those directories.

## Independently reproduced totals

| Recorded quantity | Native | Rust |
| --- | ---: | ---: |
| Complete attempt time, seconds | 15.217186 | 18.930254 |
| Observed normalized session tokens | 13,299 | 23,328 |
| Input | 3,946 | 4,693 |
| Output | 137 | 203 |
| Reasoning | 0 | 0 |
| Cache read | 9,216 | 18,432 |
| Cache write | 0 | 0 |
| Assistant requests | 4 | 6 |
| Completed tools | 5 | 6 |
| Error tools | 0 | 1 |

The Rust/native time ratio is 1.244005. The token ratio is 1.754117. All
normalized message components are present and nonnegative. Summing assistant
messages once reproduces session totals and reported observed tokens in each
arm. Message IDs are unique, assistant requests are completed, and pagination
continues to an empty final page. The exported `executed` flag is not used to
count tools.

These are complete normalized OpenCode exports, not certified raw provider
request coverage. Hidden retries, billing, and exact tool-attributable provider
tokens remain unknown. Both manifests preserve null tool-token attribution.

The complete attempt timer includes source/Git preparation, container and
credential setup, worker execution, cleanup, grading, and result publication.
Image/binary build and shared study-network setup are separate protocol costs.
Nested phase timers cannot be added to the total again.

Both recorded cgroups use the same one-CPU limit. Rust records 1.640106 seconds
of CPU throttling; native records 2.069401 seconds. Their memory peaks are
257,863,680 and 256,258,048 bytes, with no OOM or memory-limit event. These
resource observations constrain interpretation of local timing. They do not
identify the cause of the attempt-time difference.

## Quality and fairness

Each final workspace contains the same 12 non-Git files as the frozen navigation
fixture. Every file hash matches. Both Git worktrees are clean. Both transcripts
end with `request=3000;batch=1500`. This agrees with `DEFAULT_TIMEOUT_MS = 3000`
in `dispatch/config.py` and `setdefault("timeout_ms", 1500)` in `dispatch/batch.py`.
The retained network-disabled grading processes return zero and print quality
true. The reviewer verified these inputs and records rather than rerunning the
grader. This quality check concerns a read-only navigation task, not patch quality.

User prompt, agent system prompt, permissions, model/effort, HTTP transport,
resource limits, installed image, runtime mounts, and initial source are equal.
The configured model is `openai/gpt-6.1-sol#high`; both transcripts report that
model and `default` service tier. Provider weights are not independently pinned.

The only configuration difference is Rust MCP registration. A direct catalog
request to the pinned binary confirms three schemas: `code_find`, `code_read`,
and `code_apply`. Their compact JSON catalog is 2,934 bytes with the reviewer's
serializer. This is a local catalog size, not actual serialized provider schema
size or a token count. Native tools remain available in both arms. The shared
prompt permits batching. Neither arm is forced into extra native calls.

Both containers run as UID 65534 without host repository, grader, or Docker
socket mounts. The same worker and generic runtime are available in each arm.
Grading happens after the agent container is removed. Permissions deny external
directories. Credentials still share the service UID inside private state;
this review does not certify OS separation from native shell access.

## Observed failure and overhead

Rust is first in the frozen order. Its first actual MCP call is
`code_tools_code_find` with query `timeout` and `paths: ["/workspace"]`.
The tool returns `path rejected: /workspace`. The error is a tool-execution
result, not a permission denial. The transcript then uses native read/grep only.
It also reads the `dispatch` directory, which the native arm does not need.
The native arm reads the workspace directory, searches, reads the three relevant
files in one assistant request, and answers.

The failed MCP action and every fallback request remain in usage and elapsed
time. There is no successful Rust retrieval in this pair. It confirms actual
OpenCode MCP invocation and error propagation, not successful source delivery.

Rust spends 10,029 more observed tokens: 747 input, 66 output, and 9,216 cache
read. Its first request reports 3,572 input tokens versus native's 3,065.
The extra 507 input tokens are consistent with an added schema/context cost,
but exact attribution requires serialized provider requests unavailable here.
Two additional assistant requests also repeat context. The failed tool's own
recorded execution interval is only 0.015 seconds; that interval cannot explain
the whole 3.713-second attempt difference. The data do not isolate model,
scheduler, cache, or MCP startup effects causally.

Accepting absolute paths inside the configured root addresses an observed
usability failure. Its speed effect needs a separate frozen v2 comparison.
The v1 failure and totals must remain unchanged after that correction.

## Failure inclusion and conclusion

The protocol schedules eight arm-attempts. Exactly two are terminal in this pilot;
the other six are unrun, not zero-cost successes. Analysis leaves aggregate task
medians null and sets `efficacy_claim_allowed` false. Both earlier native setup
smokes are retained in the protocol, including the denied read with incomplete
usage and 1,999 observed normalized tokens. Their costs are separate setup
records, not silently discarded paired-task costs.

No omitted failed paired attempt was found in the inspected run directory.
The pilot supports fixing path usability and evaluating overhead. It does not
support a twofold improvement claim or extrapolation to new coding tasks.
