# Evidence and source traceability

Report cutoff: 11 December 2026. Inspected repository HEAD: `5b512bbb315147afc2f767b0948840945e3cabc6`. December 11 experimental artifacts include existing untracked files. A repository commit alone does not reproduce those artifacts; the bundled receipts and their hashes identify the exact inputs used here.

This report introduces no new model runs or benchmark measurements. Its calculations reproduce existing experimental records. Automated rechecking is not described as independent human annotation.

## Numeric evidence

| Report content | Bundled input | Original source |
| --- | --- | --- |
| Click: 906 claims, 249 versions, 69 nonmerge transitions, 4,482/100 calls, nine timing repeats | [Click result](click-result.txt), [timings](click-timings.tsv) | Local replay, bundled inputs verified by SHA-256 |
| Requests: one completed three-stage pair, 680.812/540.812 seconds, 698,408/498,977 tokens; earlier incomplete pair kept separate | [Requests receipt](requests-receipt.json) | [Original report](../../../reports/rust-tools-retention-completion-20261210-v2/REPORT.md), [receipt](../../../reports/rust-tools-retention-completion-20261210-v2/receipt.json) |
| cachetools: five paired two-stage episodes, group medians, four wins, predefined five-win criterion | [cachetools receipt](cachetools-receipt.json) | [Original report](../../../reports/rust-tools-fresh-small-20261210/REPORT.md), [frozen protocol](../../../reports/rust-tools-fresh-small-20261210/protocol.json) |
| Ten tasks: full union of 12 initial and 8 continuation attempts; original and corrected quality; paired ratios and repository omission | [Ten-task receipt](diverse-receipt.json), [numeric figure data](paired-task-results.csv) | [Final report](../../../reports/rust-tools-diverse-hour-20261211/parent-final/REPORT.md), [receipt](../../../reports/rust-tools-diverse-hour-20261211/parent-final/receipt.json), [verification](../../../reports/rust-tools-diverse-hour-20261211/parent-final/verification.json) |
| Batch failure and output-budget examples | Per-attempt counts in the ten-task receipt | [Loss analysis](../../../reports/rust-tools-diverse-hour-20261211/loss-analysis/ANALYSIS.md), [tool traces](../../../reports/rust-tools-diverse-hour-20261211/loss-analysis/tool-traces.json) |

`source-manifest.json` records SHA-256 hashes of the five copied inputs. `verification.json` contains arithmetic recomputed by `build_figures.py`. `raw-usage-verification.json` records a further check against all 20 original message logs: unique identifiers, input/output/reasoning/cache components, and original log hashes. Raw conversations are not bundled. The verification reads usage fields and does not publish private model reasoning.

The figure uses full-precision values. The PDF rounds percentages to one decimal place and ratios to four decimal places. The cachetools ratio of condition medians is deliberately not substituted for the ten-task median of paired ratios. Neither result is pooled with Requests or the earlier Click experiment.

## Implementation evidence

| Description | Inspected source |
| --- | --- |
| Package version 0.8.0 and fixed parser dependencies | [Cargo manifest](../../../rust/code-tools/Cargo.toml) |
| Named-context resolution, read-set checks, source-bound continuation | [Named context](../../../rust/code-tools/src/named_context.rs#L880) |
| File evidence, ranges, compact output | [Evidence representation](../../../rust/code-tools/src/evidence.rs), [batch reading](../../../rust/code-tools/src/compact_read.rs) |
| 16 KiB budget, archive/read-back checks, historical receipts | [Retention policy](../../../rust/code-tools/src/retention.rs#L384) |
| Context hook, permission checks, preserved incoming context on failure | [OpenCode plugin](../../../integrations/opencode/working_set_plugin/plugin.js#L83) |

The preceding report supplied the author name and original proposal title: [27 October intermediate report](../../../output/intermediate_report.md). The April 2027 research target and May–June defense window reflect advisor feedback.

The six-page report selects the earlier Click result and the three latest OpenCode studies. Behavioral replay, archived Python-agent experiments, and synthetic studies are not pooled with the current Rust results.

## Literature verification

The following primary publication records were opened and checked on 11 December 2026. The related-work paragraph makes only claims supported by those records; it does not claim an exhaustive novelty search.

1. [RepoCoder, ACL Anthology](https://aclanthology.org/2023.emnlp-main.151/)
2. [CodePlan, arXiv](https://arxiv.org/abs/2309.12499)
3. [MemGPT, arXiv](https://arxiv.org/abs/2310.08560)
4. [SWE-agent, arXiv](https://arxiv.org/abs/2405.15793)
5. [Impact Is Not Invalidation, arXiv](https://arxiv.org/abs/2609.25130)
