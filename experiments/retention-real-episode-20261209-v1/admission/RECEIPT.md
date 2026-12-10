# Independent-review handoff: authored episode admission

Status: scoped reference/oracle sanity passes. This is not a live episode, a retention/recovery test, or a performance result. No paid models are authorized. The host `episode.json` keeps execution budgets unset pending a separate freeze.

Independent review on 2026-12-10 removed one future-option hint from the delivered turn-2 prompt and its serialized contract copies. Oracle/reference bytes and all six historical admission receipts remain unchanged. Their public-spec hashes identify the original prompt revisions. [The editorial receipt](editorial-review.json) binds the old/current hashes and explains why no grader rerun was needed; [the independent review](INDEPENDENT_REVIEW.md) records current-package checks.

Selection and exact public behavior are recorded in [the brief](../BRIEF.md) and [the contract](../PUBLIC_CONTRACT.md). Reference patches are incremental. `patch-replay.json` verifies sequential application without reset and equality of each resulting full tree with the corresponding admitted reference. The live episode must also carry candidate changes without reset.

Six grader containers ran serially on the pinned Requests image, UID 65534, network disabled, through `episode.finalize -> run.grade -> real_cases.grade`. They graded canonical base/tests/config plus the complete candidate production package. Reference patches were not mounted in grader containers; `/references` was empty. These author snapshots had no model container/writer. The generic runner's separate synthetic proof establishes IPC/pause behavior; this admission does not claim another IPC integration run.

| Public prefix | Failing preceding input | New-requirement failure | Passing cumulative reference | Oracle checks on pass | Protected upstream pytest tests | Grader process seconds, fail / pass |
| --- | --- | --- | --- | ---: | ---: | ---: |
| Turn 1 | Original pinned base | Missing `keepends` argument | Reference 1 | 91 | 2 | 2.162 / 1.614 |
| Turns 1–2 | Reference 1 | Custom framing lacks retained delimiters | Reference 2 | 182 | 2 | 1.772 / 1.537 |
| Turns 1–3 | Reference 2 | Missing `max_line_length` argument | Reference 3 | 273 | 2 | 1.525 / 1.645 |

**91/182/273 are executed oracle assertions, not separate pytest tests.** The same two selected upstream tests pass in all six processes: `TestRequests::test_response_is_iterable` and `TestRequests::test_response_decode_unicode`. Every process reports two collected/executed/passed, zero failed/skipped/xfail/xpass/error. This is not a full upstream suite. Total grader-process wall time is 10.255 seconds, including Docker launch; it is not model latency or benchmark efficacy. No model calls, credentials or new images were used.

The private oracle maps directly to the public prefix:

- `first` checks legacy output fixtures, opt-in newline partition invariance, exact terminators/tail/types, validation before I/O, laziness, option forwarding and normal Unicode decoding.
- `second` adds custom-delimiter partitions, empty records/tail, non-overlapping matching, scoped validation/type mismatch and actual decoded/undecoded types.
- `third` adds declared limit validation, legacy-under-limit compatibility, record-level valid-prefix preservation, complete/pending overflow and lazy stop, partial-delimiter resolution including EOF, and byte/code-point units.

Future requirements appear only in host assets until their turn. Graders/references never enter a model workspace or product-engineer instructions. Public requirements allow helper modules and any implementation within `src/requests`; the oracle does not require the reference patch layout. Candidate regression-test edits are permitted and reported but cannot replace canonical checks. Source provenance in every admission resolves to `/workspace/src/requests/__init__.py` through the normal preinstalled editable runtime.

Each JSON admission pins the grader/public-spec hashes, image, actual failure, counts, process seconds and raw evidence hashes. `manifest.json` binds those receipts and the previous-prefix failures. `.venv/bin/ruff check` passes for the three author Python files. No reference/grader source changed after these six runtime checks.
