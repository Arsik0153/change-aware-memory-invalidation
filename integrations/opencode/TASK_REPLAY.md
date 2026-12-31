# Exact-task result memory (experimental)

Use this when the **same source-editing task** arrives again on exactly the same
repository files and external environment. By default the module stores changes under
`src/`, keyed by the exact task text, all regular workspace file contents and
modes, and your external context identity. Git metadata is excluded. It does not
reuse a result after a source, configuration, test, untracked-file, mode, task or
context change. Symlinks, hardlinks and special files are rejected.

This is separate from CAMI's source-prefix lookup. It does not infer semantic
validity after changes and does not automatically edit your working directory.
It creates a **new candidate that requires fresh testing**. The default v2 mode
omits changes outside `src/`. Recording alone does not certify a result's quality.

From a checkout, after solving and validating a task:

```sh
python integrations/opencode/task_replay.py record \
  --before /path/to/canonical-input \
  --after /path/to/completed-workspace \
  --task-file /path/to/exact-task.txt \
  --context-id 'toolchain-and-environment-identity' \
  --cache /path/outside/workspaces/result-memory
```

For a later request, use the same task text and context identity:

```sh
python integrations/opencode/task_replay.py materialize \
  --workspace /path/to/current-input \
  --task-file /path/to/exact-task.txt \
  --context-id 'toolchain-and-environment-identity' \
  --cache /path/outside/workspaces/result-memory \
  --out /path/to/new-candidate
```

Read the JSON `status`: `miss` makes no output; `candidate_requires_grading`
creates the new workspace. **Run your acceptance/regression checks on that
candidate before accepting it.** A successful command exit does not mean the
candidate has passed tests. The output must not already exist or be inside the
input/cache, including through a symlinked parent. Cache paths must be outside
both recording inputs. The input workspace is never patched.

Bind `--context-id` to inputs outside the repository that matter for correctness,
for example an immutable container/toolchain identity and external dependency
versions. The caller declares this boundary; the module cannot detect changes to
remote services or unspecified environment inputs. It executes no repository
scripts and makes no model requests.

Version 2 compresses changed-file content and stores a digest of the complete base
file inventory. Decompression has an explicit bound and validates each restored
file hash. Cache publication is atomic and durable on the local filesystem;
concurrent identical records converge, conflicting results are rejected, and a
failed materialization removes its own incomplete output. Version 1 records from
the frozen experiment are not silently reinterpreted as version 2 records.

## Opt in to a complete solution

Use the standalone module with a **private, trusted local cache** and clean,
reviewed before and after trees. The solution may span packages, tests, docs,
configuration and executable files. Every regular-file addition, deletion,
content edit and permission change is in scope, including ignored and untracked
files. Inspect the diff and remove generated files, test caches, build outputs,
credentials and other secrets first. Replay has no ignore list for these files.
The cache contains recoverable file contents. Keep the inputs and parent
directories stable and under your control during both operations.

```sh
python integrations/opencode/task_replay.py record --solution \
  --before /work/clean-input --after /work/clean-solution \
  --task-file /work/task.txt --context-id "$CONTEXT_ID" \
  --cache /private/replay
```

Keep the returned `solution_sha256` independently with the trusted record receipt
for this exact request. It pins the entire serialized artifact, including the
input binding and the digest of the complete expected final inventory. Do not
read or recompute the expected digest from the replay cache. Retrieve it from
your receipt as `SOLUTION_SHA256` for the later request.

```sh
python integrations/opencode/task_replay.py materialize \
  --solution-sha256 "$SOLUTION_SHA256" \
  --workspace /work/current-input --out /work/new-candidate \
  --task-file /work/task.txt --context-id "$CONTEXT_ID" \
  --cache /private/replay
```

The Python equivalents are `record(..., solution=True)` and
`materialize(..., solution_sha256=receipt["solution_sha256"])`. Pass the task as
`task_file.read_bytes().decode("utf-8")` to preserve CRLF, LF and trailing
newlines. Any change to the task bytes, context, base file paths, bytes or
modes changes the key. An absent key gives a strict `miss` without output.
Invalid pins, corrupt artifacts, unsafe paths and conflicting solutions for
the same key fail closed. There is no search for similar tasks or fallback
between modes. Only a new `candidate_requires_grading` can be produced.
**Run fresh, independent acceptance and regression checks** before use, even
when the solution supplies tests of its own.

The `cami-exact-solution-replay/1` schema uses `solutions-v1/<key>.json` under
the cache. It never writes a v2 record or admits anything to automatic replay.
The session journal, request coverage and CLI admission rules are unchanged.
Use disjoint workspace and cache paths without symlinks or `..`, and a fresh
output path outside both. This mode uses POSIX directory locking and file
permissions. It excludes the top-level `.git` entry and rejects nested Git
metadata, ambiguous names, symlinks, hardlinks, special files and special
permission bits. Only regular files and their modes are inventoried. Empty
directories, directory modes and timestamps are outside the contract.
Each workspace is limited to 10,000 files and 64 MiB total, with at most
10,000 changes and a 128 MiB artifact.

### Offline restoration check

On temporary copies of 25 successful original solves covering 10 distinct
exact inputs, the check excluded `.git` and `.pytest_cache` and compared every
regular file's path, bytes and mode. Each recording trial used an independent
cache. For the 15 later exact repeats, the target was the first recorded
solution for that input.

| Check | Default v2 | Full solution |
| --- | ---: | ---: |
| Recorded successfully | 6/25 | 25/25 |
| Restored all changed tests | 0/25 | 25/25 |
| Matched the entire clean solution | 0/25 | 25/25 |
| Matched the first solution on later exact inputs | 0/15 | 15/15 |

Nineteen solves had no changes under `src/`. The other six lost their test
changes in v2. These counts measure file restoration only. They do not measure
grading success, model savings or the frequency of exact repeats in practice.
To reproduce with the original local manifest and referenced study trees, run
from the repository root using the following command.

```sh
python -m scripts.opencode_benchmark.analysis.measure_solution_replay /path/to/records.json
```

The measured manifest has SHA-256
`e5ea91881bc47369db0bb8b6f756c88f82991209fc4166f8182615f1ce1c0826`.

## Evidence

The [full development experiment](../../reports/opencode-full-replay-20261114/README.md)
ran 80 attempts: five independent empty-memory blocks, four conditions, and the
sequence A,A,B,B within each condition. All attempts passed fresh fixed tests.
CAMI plus version 2 result memory used 53.65% less noncached token work and 49.77%
less measured pipeline time than CAMI alone, comparing medians across blocks.
Both metrics improved against plain OpenCode, static memory and CAMI in every
paired block. Ten exact-repeat hits made no model request; all ten changed-input
probes rejected reuse and their unchanged positive controls succeeded.

The first solutions, source-memory construction, replay costs and fresh quality
checks are included. Final evidence packaging is outside the timed region. This
is evidence on exact repeats of two development tasks, not 80 independent tasks
or a real-world hit-rate estimate. All 70 model sessions observed the same service
tier. Token work is not billed currency. Later SQLite compaction is measured
separately and does not retroactively change this model experiment.

### Earlier pilot

The separate prospective experiment began with an empty cache and ran two
real Click development tasks twice per condition. All eight attempts passed
fresh fixed tests. Including the initial solutions, recording, materialization,
grading and shared baseline preflight, result memory used 32.21% less noncached
normalized token work and 43.13% less measured pipeline wall time. Two expected
cache hits invoked no model. This is one dependent block of **exact repeats**,
not a result for arbitrary new tasks or a real-world cache hit-rate estimate.
Timing lacks independent host-quietness verification; token work is not billed
currency. See [the full protocol and evidence](../../reports/opencode-task-replay-20261113/README.md).

The measured runtime used version 1. Version 2 interface/storage improvements are
verified separately for source-equivalent output and fixed-test quality, without
retroactively changing that run.
