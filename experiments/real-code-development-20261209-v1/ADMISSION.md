# Focused admission of four real-code development tasks

All four cases pass focused offline admission. The two requested behavior
changes fail on their pinned base and pass with their reference fixes. Normal
protected tests pass on both base and reference. No model or build was started
for this admission. These are disclosed development tasks on familiar projects.

| Case | Base requirement | Reference requirement | Protected collected/executed/passed |
| --- | --- | --- | --- |
| Click color route | Runtime reference verified | Positive structured answer accepted | 2 / 2 / 2 |
| Click context unwind | Fails: closing Context remains current | 11 acceptance checks pass | 3 / 3 / 3 |
| Requests redirect route | Runtime reference verified | Positive structured answer accepted | 2 / 2 / 2 |
| Requests proxy isolation | Fails: caller proxy dict is mutated | 9 acceptance checks pass | 4 / 4 / 4 |

Navigation answer grading executes 17 acceptance checks for Click and 14 for
Requests, including strict JSON booleans and source anchors. Each navigation
reference was also exercised independently of answer parsing. Every protected
run reports zero failed, skipped, xfailed, xpassed, or error cases. Counts refer
to selected tests, including parameterization. They are not a complete project
regression certificate. Duplicate admission executions are not new independent
tests or model trials.

## Pinned runtime and source

- Click commit `934813e4d421071a1b3db3973c02fe2721359a6e`, image
  `sha256:22454a891ade46a156f315eb56f9f051e30e0f4d61f2ba76a13e49d687267864`.
- Requests commit `0e322af87745eff34caffe4df68456ebc20d9068`, image
  `sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d`.

The canonical exports retain all 147 Click and 131 Requests tracked entries.
Their inventories were checked after admission. Requests' two original relative
certificate symlinks remain inside the exported root. No source, test, or config
was silently removed to make admission pass. Reference copies modify one
production file per behavior task. Upstream bare corpora remain unchanged.

The containers use the ordinary `/opt/project-env` editable installation, UID
65534, read-only source mounts, one CPU, a 512 MiB memory limit, and network none.
No `PYTHONPATH` override, model endpoint, credential, or provider proxy is used.
The trusted pytest module loads before target code and must originate outside
the workspace. Actual regression node IDs/counts, image/source/grader hashes,
and raw commands/results are pinned in [manifest.json](manifest.json) and
the `admission/` JSON receipts.

## Review and isolation

Independent static review verified navigation facts and source anchors against
the pinned upstream blobs. It also found two coverage gaps, corrected before
admission: JSON numbers were accepted as booleans, and session inheritance for
None-valued request settings was not checked. Numeric-boolean rejection has a
small direct grader check. Runtime reference admission covers the added custom
session and environment-CA assertions.

The independent reviewer confirmed closure of those findings and checked all
eight admission records against the current grader hash and collected counts.
Case metadata is freeze-ready. The shared runtime adapter gate remains pending,
and the manifest still authorizes no model calls.

The public prompts declare submission policy. Behavior grading combines the
candidate production package with canonical upstream tests/configuration; model
test changes are allowed and reported separately. Navigation must leave source
inputs unchanged, with generated Python/pytest caches declared separately.
The shared runtime adapter must enforce those policies before paid evaluation.

The entire authoring directory stays outside model mounts. Reference patches
are controller-only admission artifacts. Ordinary candidate grading receives
an empty `/references` directory; reference patches and gold source are not
mounted. The generic adapter's no-model exposure/overlay checks are a separate
readiness gate. No speed, token reduction, or broad quality result follows from
these focused checks. No real model calls are authorized by this receipt.
