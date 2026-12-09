# Metadata selection for the next real-code development cases

The manager accepted Click and Requests after metadata admission on 9 December
2026. Selection precedes new real-code task authoring and timings. Pytest is the
reserve. Packaging fails the minimum eligible-text size. This is disclosed
development on familiar public projects, not an independent heldout set.

## Fixed admission and count rule

Use existing local pinned upstream corpora first. Require 80–800 eligible text
files, an available upstream license, normal test configuration, and a feasible
offline grading path. No clone, model trial, solution, closed heldout answer,
or new timing was used to choose repositories. Behavioral admission remains
pending; test configuration alone does not establish a passing offline grader.

Counts use `git ls-tree -r -l -z HEAD` and Git's text/binary classification from
`git diff --numstat -z --no-renames EMPTY_TREE HEAD`. Count ordinary executable
or nonexecutable blobs no larger than 4 MiB. Exclude hidden path components,
nonregular entries, Git-classified binary files, generated dependency locks,
and vendor/build/generated/asset directories. The directory-name exclusion set
is `vendor`, `vendors`, `vendored`, `third_party`, `third-party`, `thirdparty`,
`node_modules`, `external`, `extern`, `ext`, `build`, `dist`, `target`,
`generated`, `_generated`, `__pycache__`, `_static`, and `_themes`, plus
`*.egg-info`. Dependency-lock exclusions are `Cargo.lock`, `package-lock.json`,
`yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`, `uv.lock`, and `requirements/*.txt`.
The last rule removes Click's six compiled requirement files from the preliminary
128-file count, leaving 122. Counts are text-file counts, not Python-file counts.

This size filter does not authorize stripping required fixture files. Export
must preserve normal source/test behavior in both arms. UTF-8/size handling,
dependencies, and necessary symlinks need explicit fixture/runtime admission.
No source or solution bodies were surfaced during selection. Test manifests,
dependency declarations, license headers, path metadata, and commit metadata
were inspected. Git performs its internal binary classification.

| Repository | Tracked files | Eligible text | Python subset | Eligible bytes | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Click | 147 | 122 | 70 | 811,641 | Selected |
| Requests | 131 | 92 | 35 | 597,996 | Selected |
| Pytest | 601 | 565 | 256 | 5,486,536 | Reserve |
| Packaging development checkout | 90 | 68 | 35 | 522,840 | Below 80 |

Click and Requests provide two moderate library domains, command-line interfaces
and HTTP clients, with local source and test trees. Pytest is eligible but larger.
No predicted Rust advantage or historical timing score ranks the candidates.

## Exact source pins and normal tests

- Click: `/root/apps/change-aware-memory-invalidation/data/corpora/click`, bare,
  `934813e4d421071a1b3db3973c02fe2721359a6e`, release 8.1.8 on 19 December 2024.
  Upstream `https://github.com/pallets/click.git`; BSD notice in `LICENSE.txt`.
  `pyproject.toml` selects `tests`; tox runs pytest with `requirements/tests.txt`.
- Requests: `/root/apps/change-aware-memory-invalidation/data/corpora/requests`,
  bare, `0e322af87745eff34caffe4df68456ebc20d9068`, release 2.32.3 on 29 May 2024.
  Upstream `https://github.com/psf/requests.git`; Apache 2.0 notice in `LICENSE`.
  `pyproject.toml` selects `tests`; tox runs pytest with `requirements-dev.txt`.
- Reserve Pytest: `data/corpora/pytest`,
  `b55ab2aabb68c0ce94c3903139b062d0c2790152`.
- Excluded Packaging checkout: `data/corpora/packaging-development-v1`,
  `f58537628042c7f29780b9d33f31597e7fc9d664`.

Readiness gaps are explicit. Root `.venv` lacks Click's build backend `flit_core`
and Requests' `pytest-httpbin`, `httpbin`, and `trustme` test dependencies.
Installed packages in that environment do not certify the isolated grader image.
Requests also has two certificate symlinks, `tests/certs/mtls/client/ca` and
`tests/certs/valid/ca`. Preserve verified in-root relative links symmetrically,
or declare an identical exclusion only after proving it irrelevant. The current
blanket symlink-rejecting grader requires explicit adaptation, not silent removal.

## Task-family allocation before new timings

| Case family | Repository | Required scope |
| --- | --- | --- |
| Navigation and cross-file analysis | Click | Trace a real behavior across 1–5 source files. |
| Behavioral change | Click | A deterministic offline change across 1–5 source files. |
| Navigation and cross-file analysis | Requests | Trace a real behavior across 1–5 source files. |
| Behavioral change | Requests | A deterministic offline change across 1–5 source files. |

Send high-level intents for review before gold authoring. Exclude known previous
task IDs using metadata only. Verify navigation references independently. For
behavioral changes, prove that base fails the new requirement and gold passes,
while protecting relevant existing tests. Keep external graders and answers
outside the model workspace. Retain all four tiny controls in the next protocol.
Freeze tasks, source inventories, test environment, quality gates, profiles,
and accounting before any new model timings. A repository that cannot meet
offline admission must be resolved or replaced before those timings begin.
