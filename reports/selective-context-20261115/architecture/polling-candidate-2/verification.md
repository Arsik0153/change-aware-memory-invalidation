# Boundary evidence before strict omission

All development cases use authored source fixtures and synthetic conversations. Do not inspect hidden fixtures or run a model task during this design stage. The passed Docker shell probe establishes the task-filesystem/egress boundary only; it does not establish retention or composition.

| Probe | Required observation |
|---|---|
| Fresh session / different service process / mismatched workspace | No inherited coverage even when source hashes match. |
| Read completed, no later request | No credit; source retransmits. |
| Same request / equal timestamps / missing timestamp / unsupported message | No credit; a later provable request is required. |
| Exact native lines 10–20; request lines 15–25 | Retained 15–20, source bytes 21–25; no whole-file claim. |
| Missing result / missing fence / incomplete context / changed result hash | Coverage rebuilt without that proof; uncertainty uses empty coverage. |
| Failed read / executed:false / arbitrary Shell cat | Failure and arbitrary Shell give no coverage. executed:false grants nothing; a verified completed read still needs the normal fence. |
| Edit before verification / edit outside delivered span / rename / symlink escape | Version mismatch retransmits; escaping paths rejected; old positions never remapped. |
| Numbered source includes colon, CRLF, no final newline, Unicode, long lines | Only exact supported roundtrip formats receive coverage; ambiguous normalization retransmits. |
| Truncated CLI output or native output / CLI piping | No full-packet credit. Unknown or unsupported transformations receive no coverage. |
| Failed stdout / timeout / crash after pending write | Pending alone never omits source; retry is safe. |
| Packet containing only retained references | Does not become a replacement origin for the original source text. |
| Compaction requested concurrently with CLI output | Owner refuses transition until run idle; generation revoked before subsequent compaction. A context-GET-only implementation must fail this case. |
| Worker death / restart / lost live ownership / config changed | Endpoint closes, capability revoked, next conversation request uses no stale coverage. |
| Duplicate requests / parallel tool calls | Single owner serializes state; duplicate transmissions allowed, duplicate receipt promotion idempotent. |
| Bounded-context composition below/near/above limit | Inspect or instrument installed provider request assembly with an authored local recorder/fake provider. Demonstrate exact original tool text is included without undocumented pruning. A recall answer is not sufficient. Above proven bound stop/restart with fresh source. |
| Shell-versus-MCP provenance | Author exact packets at several sizes and verify pending receipt mapping from retained results after all wrappers. Switch recommendation only if CLI provenance cannot meet the strict contract. |
| Uncontrolled shared host service | Observation-only/full packet even if the latest context GET looks identical. |

Initial milestone: implement pure reconciliation and CLI packet association, and pass deterministic cases with `observe_only`. Runtime proof then enables a tested supported profile; absent proof, preserve useful source selection and parsing-cache gains while transmitting source bodies. No benchmark claim or provider-visible retention claim follows from schema conformance alone.
