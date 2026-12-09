# V5 Click navigation: stopped after 2/16 attempts

Both arms pass 17 acceptance checks, two canonical tests, source immutability
and complete observed usage. No command or tool errors occurred. One run per arm:

| Arm | Full seconds | Observed tokens | Assistant requests |
| --- | ---: | ---: | ---: |
| Rust | 29.083191 | 32,741 | 5 |
| Native | 29.552568 | 25,491 | 5 |

Rust/native is **0.984117 time / 1.284414 tokens**. This is negative for token
work and does not establish a time improvement or the twofold goal. All startup,
auth, tool, model, cleanup and grading costs remain. Total: 58.635758 seconds,
58,232 observed tokens and 10 assistant requests across these two workflows.

The candidate used code_read and code_find, but explicitly requested
`view="lines"`. This live pair did **not** exercise syntax-aware definition
expansion. Do not assign the result to that unexercised capability. Fourteen
scheduled attempts remain unrun; STOPPED.json blocks further paid execution.

Product/controller: `937e110`; boundary fix `0b7881b`; readiness fence `017f438`.
The [complete frozen protocol](protocol-real-v5-v2.json) retains all 4 real cases,
4 controls, original limits, model, source/grade/image pins and ordering.
See [compact receipt](diagnostic-real-v5-first-pair.json) and
[raw file hash manifest](diagnostic-real-v5-hashes.json). Raw execution remains at
`runs/rust-tools-real-20261209-pilot-v2`; protocol SHA-256 is
`13b597def78bcafb12b3b1d41f51887e615a3f958580cedf02b31cb2970c752d`.
No large archive or new chart is created. Independent read-only pair review found no discrepancies; no separate audit report was created.

The goal stays active. Next: read-only interface/adoption analysis by the product
engineer. No product edits before the PM approves that plan; a later integration
pair requires separate authorization. No remaining suite runs or paid reruns now.
