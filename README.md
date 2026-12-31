# CAMI

CAMI finds Python, JavaScript, and TypeScript definitions in working trees and Git revisions without importing target code. Its research engine maintains a fixed cohort of repository claims and measures how Git-aware selection changes validation cost and memory availability. Synthetic demonstrations are separate from real datasets.

Ongoing Rust/OpenCode development follows the [working manifest](docs/working_manifest_ru.md)
and [continuation guide](docs/continuation_2026-12-09_ru.md), including the twofold
speed/token goal, honest comparisons, agent roles, and server resource limits.

## Rust tools for OpenCode · 11 December 2026

For coding tasks inside a repository, start with the
[coding profile and launch instructions](integrations/opencode/RUST_TOOLS.md#opt-in-coding-profile).
It keeps the four working-set tools and omits OpenCode management and MCP
resource browsing. Use the original working-set profile if you need those
operations. The [three-task pilot](reports/10wh-catalog-pilot-20261231.csv)
compares the two profiles with native OpenCode under the same benchmark agent.

The [six-page research report](output/thesis-research-1-intermediate-20261211/report.pdf)
and [supporting data](output/thesis-research-1-intermediate-20261211/README.md)
cover three distinct comparisons. The twofold speed and token goal remains open.

- [Requests](reports/rust-tools-retention-completion-20261210-v2/REPORT.md) completed one three-stage pair. See the [integrity review](output/benchmark-integrity-review-20261210/REVIEW.md).
- [cachetools](reports/rust-tools-fresh-small-20261210/REPORT.md) completed five pairs and missed the predefined consistency criterion.
- [Ten tasks across five repositories](reports/rust-tools-diverse-hour-20261211/parent-final/REPORT.md) passed for both variants after correcting a grader count. Median paired reductions were 2.7% in time and 11.2% in tokens. Both reversed when sortedcontainers was omitted. The [initial stop](reports/rust-tools-diverse-hour-20261211/REPORT.md), [amendment](reports/rust-tools-diverse-hour-20261211/parent-final/amendment.json) and [loss analysis](reports/rust-tools-diverse-hour-20261211/loss-analysis/ANALYSIS.md) document the limitations.

The December study scripts in `experiments/rust-tools-*` are archived with their original hashes.
Their absolute paths refer to the study machine. Upstream checkouts, generated copies
and raw sessions remain local. The bundled report data supports offline recalculation.

## Find definitions in the worktree or a Git revision

```bash
uv run cami find run_experiment --repo .
uv run cami find cami.engine.run_experiment --repo . --format json
uv run cami find run_experiment --repo . --revision HEAD --format json
uv run cami find src/cami/engine.py:run_experiment --repo . --source-root src --exclude vendor --format json
```

Without `--revision`, `find` reads live working tree bytes, including unstaged
changes and untracked source files. Explicit `--revision HEAD` or a commit ID
reads Git objects even in a dirty checkout. Neither mode imports target code or
changes the Git index.

`find` returns definitions, signatures, and incoming and outgoing static relations.
JSON schema version 3 reports `found`, `not_found`, or `ambiguous`, preserves
duplicate definitions, and distinguishes complete from partial input coverage.
Worktree content IDs are separate from commits. Persistent immutable generations
are reused across processes after fresh capture verification. The worktree
consistency contract is `verified_readset` over an interval, not an atomic
filesystem snapshot. Runtime observations are separate from the deterministic
search payload. The static graph remains partial.

For `.js`, `.jsx`, `.ts`, and `.tsx`, install Node.js 24 and npm 11, then run
`cami setup-typescript` once in the active Python environment. Setup installs the
pinned TypeScript 6.0.3 compiler from CAMI's own lockfile into your user cache.
It supports read-only packages and relocated environments. `find` never runs npm
or project scripts.

```bash
cami setup-typescript
cami find createUser --repo /path/to/next-app --format json
cami find registerUser --repo /path/to/next-app --revision HEAD
```

The compiler returns syntax signatures, evidence sites, imports, named reexports,
calls, JSX uses, diagnostics, and unresolved references. It does not typecheck or
infer types. Missing compiler resources return an actionable error. Healthy
Python matches remain available with partial coverage in a mixed repository.
See the [TypeScript contract](docs/typescript_analyzer_ru.md) for supported resolution and limits.

See the [symbol search contract](docs/symbol_search_ru.md) for matching and exit
codes and the [worktree index contract](docs/worktree_index_ru.md) for capture,
exclusions, persistence, and failure behavior. The research `run` command keeps
its existing contract.

## Exact repeated-task result memory (experimental)

The [result-memory CLI](integrations/opencode/TASK_REPLAY.md) records source changes
and creates a new candidate only for an identical task, repository input and
external context. Every candidate requires fresh tests; changed inputs miss.
The same module is available as a [standalone 3,450-byte CLI](artifacts/replay/README.md)
for Python 3.12+, with no third-party Python dependencies. Python is not bundled.
Its deterministic build and empty-environment behavioral checks are included;
packaging does not change the replay algorithm or establish another speedup.
A [full development experiment](reports/opencode-full-replay-20261114/README.md)
passed all 80 attempts across five fresh-memory blocks and four conditions.
CAMI with exact-result reuse reduced median noncached token work by 53.65% and
measured pipeline time by 49.77% relative to CAMI alone, including initial
solutions and memory costs. Both metrics improved against every comparator in
every block. These are exact repeats of two development tasks, not 80 independent
tasks or evidence for arbitrary new tasks, semantic reuse after changes, or the
existing source-prefix lookup. Token work is not billed currency.

The subsequent [heldout Packaging replication](reports/opencode-heldout-full-replay-20261114/README.md)
completed all 80 attempts: 78 passed the primary gates, while two retained
incomplete provider telemetry after transport errors. All ten exact-repeat hits
passed fresh grading. The preregistered overall verdict is inconclusive; separate
post-run quality checks of the two preserved solutions do not repair missing usage.
The [40-attempt source-memory ablation](reports/opencode-replay-ablation-20261114/README.md)
did not support removing CAMI: only two of four complete pairs improved both token
work and time with plain+replay, and one candidate block had incomplete telemetry
and a dependent cache miss. All attempts and unknown usage are retained.

The [subsequent storage upgrades](reports/opencode-generation-compression-20261114/README.md)
removed redundant values and compressed generation JSON, reducing median SQLite
size from 36.76 MB to 7.72 MB on the same ten source-memory databases. Histories
and public outputs remain unchanged. Compared with the intermediate compact
format, compression reduced peak memory of the local read process by 39.18% and
its complete process time by 4.70%, with separated ranges in all ten cases.
Full MCP latency remains inconclusive; the full model experiment describes the
earlier frozen version.

## OpenCode memory integration

The [OpenCode adapter](integrations/opencode/README.md) exposes the same local
MCP `memory_lookup` tool for a static origin-memory catalog and CAMI-maintained
memory. CAMI checks the live worktree and withholds source-linked notes requiring
review; static memory explicitly reports that current validity is unchecked.
Native code search and editing tools remain available. Atomic catalog preparation
now handles all 329 source notes in three fresh runs; the previous sequential
implementation exceeded its database bound after 131 notes. [Preparation evidence](reports/opencode-batch-preparation-20261104/summary.json)
and [the preserved failure](reports/opencode-preflight-20261104/summary.json)
are separate from agent-task results. An end-to-end speed or quality advantage
for source-prefix lookup alone has not yet been established. The exact-task
result reuse above is a separate mechanism.

The [frozen comparison protocol](reports/opencode-study-design-20261104/protocol.json)
compares plain OpenCode, static memory and CAMI on the same model, task versions
and limits, including construction and repeated tasks after source changes.
Development runs and failed attempts are retained separately from the sealed
final task set. The [completed development v3 series](reports/opencode-development-v3-final-20261104/summary.json) contains 36 operationally
complete, quality-passing trials. It did not establish superiority under the
frozen six-pair criterion; a recorded auxiliary workload also disqualifies the
primary wall-time claim. All failures from earlier versions remain separate.

The literal development variant uses authenticated `source_excerpt_equals` records:
exact Python definition prefixes and truncation flags, including physical decorator
opening lines. Unrelated edits can preserve literal support without changing
manual-note review rules. [Capability evidence](reports/opencode-source-excerpt-capability-20261104/report.json)
includes the failed prototype, its independent counterexample, correction and
241 passing memory tests. Optional compact responses retain payload content and
write full audit receipts, whose I/O and storage must be charged. These changes
have not yet established a model-level benefit. The first literal pilot stopped
after two paid sessions because its format observer rejected OpenCode's genuine
`idle` lifecycle message. [The correction and 38-array replay](reports/opencode-lifecycle-format-fix-20261104/report.json)
preserve the failed pilot separately; a repaired experiment uses a new version.

The [completed literal v5 series](reports/opencode-development-v5-final-20261105/README.md)
preserves all 36 attempts: all solutions passed fixed tests, but one static-memory
trial failed controller admission on a genuine `system` message. Original status
and paid costs are retained. No primary advantage is established: CAMI used less
non-cached normalized token work than plain OpenCode in all three descriptive
blocks, but took longer in all three; comparisons against static memory were
mixed. CAMI withheld 12 obsolete literal observations that static memory returned;
this measures exposure, not causal reliance or 12 independent cases. The sealed
final task set still has zero model sessions. Work resumed on November 6. The [typed message-admission fix](reports/opencode-control-record-fix-20261106/report.json)
passes 416 controller/analysis tests and replays all 74 complete v3–v5 message
arrays without rewriting historical outcomes. The [v5 cost diagnosis](reports/opencode-v5-cost-diagnosis-20261106/README.md)
separates local memory work from overlapping tool intervals and the unassigned
model/session time; it motivates bounded lookup profiling, not a speculative Rust rewrite.

The [completed v6 comparison](reports/opencode-development-v6-final-20261106/README.md)
passes operational admission and fixed quality checks in all 36 trials, but does
not establish superiority. CAMI uses less normalized token work in one of three
blocks against plain OpenCode and two of three against static memory. Cache
cleanup requested during the study disqualifies its primary wall-time comparison;
all trials and timings remain available. Static memory returned 11 obsolete
literal observations; CAMI withheld 12, across two distinct obsolete records.
Different queries selected different observations, so these counts do not prove
causal reliance or a quality advantage. Every arm requested priority service,
but all 469 exported assistant observations reported `default`; delivered fast
service is not established. The final task set still has zero model sessions.

The [independent v6 audit](reports/opencode-v6-independent-audit-20261106/README.md)
reproduces the analysis and accounts for memory construction, storage, tool output
and resource use. A common [readable-memory projection](reports/opencode-readable-projection-prototype-20261106/README.md)
preserves essential visible claims across all 24 recorded packets while reducing
display bytes; it remains an offline prototype with no token or model benefit
established. Separately, [source-line reuse](reports/opencode-source-segment-reuse-implementation-20261106/README.md)
preserves complete Click indexes while avoiding repeated line preparation within
each module. Its initial whole-module buffer passed correctness checks but
[failed a predeclared memory screen](reports/opencode-source-segment-candidate3-review-20261106/README.md)
on an authored long-tail file. That candidate is stopped before real-tool timing;
a bounded prefix buffer is being checked separately. Correctness checks do not
establish an end-to-end speedup.

The [bounded prefix fix](reports/opencode-source-prefix-implementation-20261106/verification.json)
passes 137 targeted tests and exact Click index comparisons. Its [separate repeated resource screen](reports/opencode-source-prefix-candidate4-review-20261106/README.md)
passes all 20 attempts without the material memory regression; CPU and wall-time
differences from the prior baseline are within measured variation. Temporary
line buffers are explicitly released after successful traversal. A [standalone readable projection](reports/opencode-readable-response-implementation-20261106/IMPLEMENTATION.md)
also passes authored tests and all 24 packet checks, with fresh embedded receipts
and exact compact fallback. Opt-in adapter/controller wiring and a separate
receipt verifier now support this mode. [Full verification](reports/opencode-readable-full-verification-20261106/checks.json)
passes all 1694 tests, Ruff and mypy on unchanged source at `fe07667`. Pinned
runtime [checks](reports/opencode-readable-runtime-preflight-20261106/README.md) pass all six
configured stdio cases and all three OpenCode no-model arms. A root progress-log
error in the first attempt and the complete successful second attempt are retained.
No readable task-model study has started.

The [repeated actual-tool comparison](reports/opencode-source-prefix-mcp-confirmation-20261106/README.md)
finds 14.60% lower median wall time and 16.26% lower CPU time for a lookup after a
source change, with matching outputs and work in all five pairs. The other four
lookup cases, preparation wall time and whole local workflow wall time show no
measurable difference. Process RSS peak increased by 4.65 MiB; cgroup peaks were
similar. This is a bounded local timing result, not an OpenCode task advantage
or a reduction in RAM usage. All 65 profile/quiet calls and failed buffer
candidates are retained, with raw states, exact dependencies and standalone plots.

The [storage diagnosis](reports/opencode-memory-storage-diagnosis-20261106/README.md)
identifies repeated state JSON and dependency edge sets as the largest database
contents. Two [lossless storage prototypes](reports/opencode-memory-storage-prototype-20261106/README.md)
reconstruct every original row exactly from smaller fresh files. They use explicit
experimental schemas; production storage and historical evidence remain unchanged.
No latency or RAM improvement has been measured for these encodings.

## Install and run the offline demo

Use Python 3.12 and uv. If uv is missing, install it into a local tool directory:

```bash
python3 -m pip install --target .tools uv==0.12.21
export PATH="$PWD/.tools/bin:$PATH"
uv sync --locked --extra dev
uv run cami demo --out runs/demo-new
uv run pytest
uv run ruff check .
uv run mypy src/cami
```

`demo` creates a real synthetic Git history, executes all seven policies, and writes `runs/demo-new/report/`. No Docker, API key, or network is used by the demo. An existing output directory is always rejected. Choose a new output path for another run.

The small checked-in example uses a bundled synthetic Git history. Restore it once in a fresh clone, then run the command contract:

```bash
git clone examples/demo/repo.bundle examples/demo/repo
uv run cami check-inputs --config examples/demo/run.json
uv run cami run --config examples/demo/run.json --out runs/example-new
uv run cami score --run runs/example-new --labels examples/demo/labels.jsonl --out reports/example-new
uv run cami compare --runs runs/demo-new/keep_all runs/demo-new/all_validate runs/demo-new/file_validate runs/demo-new/symbol_validate --labels runs/demo-new/dataset/labels.jsonl --out reports/comparison-new
```

## Run isolated behavior probes

Build the image outside measured probe execution. Record its full repository digest from the inspect output.

```bash
docker build -f docker/Dockerfile.probes -t cami-probes:py312-pytest842 .
docker image inspect cami-probes:py312-pytest842 --format '{{json .RepoDigests}}'
export CAMI_TEST_IMAGE='docker.io/library/cami-probes@sha256:YOUR_ACTUAL_DIGEST'
uv run pytest -m docker
```

The locally verified digest is recorded in [implementation_status.md](docs/implementation_status.md). Build attestations can change the derived image digest. Always use the actual digest, never a floating tag in run configurations.

A behavior claim supplies an immutable probe hash, exact pytest node ID and environment profile. CAMI performs three parent repeats before admission and three repeats per selected child. Only three matching assertion failures contradict a claim. Collection, import, crash, timeout and inconsistent outcomes yield insufficient evidence. Repository and probe mounts are read-only; the container has no network, no capabilities, a non-root user and fixed resource limits. Probes must contain their own fixtures; repository conftest and automatic pytest plugins are disabled.

## Prepare the real Click pilot

Fetch source data before running CAMI. `run` disables Git lazy fetching.

```bash
git clone --no-checkout https://github.com/pallets/click.git data/corpora/click
uv run cami prepare-pilot --repo data/corpora/click --out data/pilot/click-new
uv run cami pilot-run --dataset data/pilot/click-new/dataset.json --out runs/click-new
uv run cami pilot-report --runs runs/click-new --out reports/click-new
uv run cami pilot-environments --dataset data/pilot/click-new/dataset.json --image "$CAMI_TEST_IMAGE" --out runs/click-environments-new
uv run cami annotate-export --dataset data/pilot/click-new/dataset.json --out reports/click-annotation-new
uv run cami freeze --dataset data/pilot/click-new/dataset.json --out runs/click-protocol-new
```

The pilot selects the last 12 non-merge first-parent transitions through Click 8.1.8. Up to ten exact top-level function claims per parent are sampled with seed 42 before reading child source. An independent tokenizer supplies parent structural evidence. No child labels are generated. These adjacent pairs share one episode cluster.

`pilot-environments` checks one finite Click invocation on each parent only. It
writes observations and an `environment_report.json` with schema version 2; it
does not execute children, generate confirmation receipts, or admit claims.
Failed runs retain completed parent observations and a failure record. Earlier
environment reports remain historical artifacts. This smoke check does not
establish full historical test compatibility or independent parent truth.

## Annotate, freeze and analyze

See [annotation_guide.md](docs/annotation_guide.md) for the import format and independent-review procedure. Import retains all original answers and adjudication history:

```bash
uv run cami annotate-import --input annotations.json --out data/annotations/import-001
uv run cami freeze --dataset data/dataset.json --out runs/protocol-001
uv run cami analyze --dataset data/dataset.json --runs RUN_DIR_1 RUN_DIR_2 --labels data/annotations/import-001/labels.jsonl --out reports/analysis-001
uv run cami prepare-scenario --dataset examples/demo/dataset.json --mode hidden_missing --drop 0.50 --seed 42 --out runs/scenario-001
```

`compare` requires one shared cohort and scenario. `analyze` handles explicitly declared multiple populations, checks complete paired policy sets, separates repositories, strata and replay sequences, and uses declared episode clusters for paired bootstrap. It reports micro rates and repository macro rates separately. Reliability remains exploratory with fewer than 50 contradictions or fewer than 20 clusters containing contradictions.

A freeze hashes configs, cohort records, evidence, probes, graph views and available annotations. It never runs a validator. Missing annotations remain explicitly pending. Held-out `run` requires `frozen_protocol_path` pointing to a matching `protocol.json`; add this path after freeze. The reference field is excluded from the sealed configuration digest. Held-out preflight must reproduce the sealed cohort and exclusions; any change fails the run. Execution requires the recorded local Git repository even though the frozen source evidence is portable.

## Read the artifacts

Every completed run contains a manifest, immutable claims and provenance, selections, validations, states, transitions, costs, evidence and logs. `last_checked_commit` changes only after validation. Carried claims remain distinguishable from claims confirmed at the current revision. Direct invalidation withholds memory without declaring it false. Previously withheld claims are rechecked by validating policies, including after reverts.

Only the evaluation and annotation tools read child labels. Policies and validators receive no labels. Scoring rejects incomplete runs, changed artifacts, incompatible cohorts and incomplete label coverage. Zero-denominator metrics are null with a reason.

Costs separate actual validations, logical validations, cache hits, preflight, initial indexing and incremental indexing. Cached durations are reconstructed estimates, not measured end-to-end times. CPU time covers the analyzer process; container and child-process CPU are not measured. Provenance preparation costs and annotation minutes remain separate. The real pilot uses one fixed execution order, so its measured times are operational observations rather than a final timing comparison.

M6 is not enabled or implemented. No paid requests are made. It requires a separate model, API key, explicit budget and frozen protocol. The executable M0–M5 prototype and pilot do not complete independent annotation or establish the research hypothesis.

Exit codes are 0 for a completed operation, 2 for invalid inputs, 3 for a missing required resource and 4 for an interrupted or incomplete operation.

## Demonstrate structural provenance closure

```bash
uv sync --locked --extra dev
uv run python scripts/demo_structural_closure.py --out runs/structural-closure-dev-001
```

Use a new output directory for each invocation. The command creates four fixed synthetic claims,
prepares hash-bound derived provenance from parent inputs before child commits exist, and runs
`all_validate`, `symbol_validate` with original incomplete provenance, and `symbol_validate` with
closed provenance. It checks six authored transitions with an independent tokenizer oracle and
executes each variant five times in rotating order. `summary.json` records selection reasons,
verdicts, carried claims and full CLI wall times. A reduction in validations is not a speedup claim.

The [development addendum](docs/protocol_1_1_structural_closure_v1.md) defines the narrow closure
criterion. Fixture automation cannot authorize real or held-out data and does not create independent
human reviews. See the [demonstration report](docs/structural_closure_demo_ru.md) for measured results
and the remaining experiment requirements.

## Аудит и подготовка следующего эксперимента (2026-10-01)

Подробный результат, ограничения и команды: [русский отчёт](docs/next_stage_report_ru.md).
Исходный протокол 1.0 сохранён; [вариант 1.1](docs/protocol_1_1.md) отдельно проверяет
правило отбора для точных структурных утверждений. Это development-абляция, а не
подтверждение качества без независимых labels.

Новые инструменты:

- `scripts/diagnose_selection.py` — причины и пересечения fallback на фиксированном пилоте.
- `scripts/benchmark_pilot.py` — исходный код 1.0, исправленный 1.0 и вариант 1.1;
  три повторения, seed 42, отдельное заполнение и использование кеша.
- `scripts/prepare_main.py` — фиксированная выборка, parent-only генерация, пакеты
  разметки и импорт независимых parent-подтверждений.
- `scripts/verify_cami.py --out NEW_DIRECTORY` — тесты и статический анализ без
  перезаписи прежних журналов.

Подготовлены 600 основных кандидатов и три replay-последовательности; независимые
receipts и labels ещё не получены. Формы и дальнейшие действия описаны в
[инструкции разметчикам](docs/annotation_next_stage_ru.md). Held-out оценка и M6
не запускались.

Product memory commands and the agent consumption flow are described in
[Рабочая память для CLI-агента](docs/product_memory_ru.md).

Product background refresh and agent workflow: [cami watch](docs/watch.md).

`cami analyze` also writes `intervals.csv`: interval estimates and bounds, unavailable
reasons, and counts of original clusters with positive metric denominators for the
left policy, right policy, and both. Comparison names specify left minus right.
The same counts appear as `denominator_support` in JSON. Blank CSV counts (JSON
null) mean diagnostics were not computed, including replay and not-applicable
metrics; they do not mean zero support. These counts do not establish interval
calibration. The [synthetic development study](docs/bootstrap_study_2026-10-29.md)
explains why interval availability must be reported alongside conditional coverage.

## Результаты на 4 ноября 2026 года

[Обзор новых результатов](docs/research_findings_2026-11-04_ru.md) и
[обновлённый исследовательский отчёт](docs/research_progress_report_2026-11-04_ru.md):
применимость binding gate на 504 реальных parent-кандидатах, восстановление
behavior-памяти, ограниченная проверка структурного переноса, Requests package-only
projection и исправление кеша при смене Git mode. Полная проверка исправления:
1124 passed на e810a09. Независимые parent reviews и child labels остаются
незавершёнными; основная held-out оценка ещё не выполнена.

Текущий [PDF-отчёт v10](reports/research-20261104/report-delivery/CAMI_research_progress_2026-11-04.pdf)
содержит 17 страниц и 11 рисунков: новую когорту Packaging с завершённым независимым
аудитом и офлайн-корпусом, реальные истории Click с merges, два опыта negative carry
и прежние результаты о доступности. Все страницы визуально проверены.
В [ZIP v10](output/research-progress-20261104-v10.zip) включены 7005 файлов evidence
и реестр 152 проверяемых чисел; сверены 7026 payload hashes.
[Запись доставки и SHA-256 архива](reports/research-20261104/report-delivery/delivery.json).
Команды сборки и упаковки: `scripts/build_research_report.py` и
`scripts/finalize_research_report.py`; упаковка требует записи визуальной проверки,
привязанной к SHA-256 конкретного PDF.

PDF v7 также включает
[периодическая перепроверка и граница K−1](docs/periodic_audit_bound_2026-11-04.md).
Конечная модель дополнена опытом на 12 Git children и 93 Docker executions;
исследовательская обёртка подтверждает предсказанные 1 и 3 ошибки для K=2 и K=4.
Производственная политика пока не изменена. Полная проверка накопленных изменений
на 61a04bf: 1140 passed; обёртка дополнительно покрыта профильными тестами.

Для периодического опыта также подготовлен полный raw evidence ZIP:
`output/periodic-audit-raw-20261104-v1.zip`. Он содержит логи, Git fixture и точные
runtime sources; Docker image в него не входит. Хеш и инструкция проверки —
в [разборе опыта](docs/periodic_audit_bound_2026-11-04.md), отдельная запись доставки —
[periodic-raw-delivery.json](reports/research-20261104/periodic-raw-delivery.json).

В PDF v6 включены [графовые ограничения на реальных parent-снимках](docs/parent_graph_fallback_2026-11-04.md).
У всех 63 behavior-кандидатов присутствуют одновременно локальные и глобальные
unresolved-флаги; снятия одного глобального fallback недостаточно для выборочного
отбора. Проверены parent-источники; child-результаты не использовались.

[Проверяемый реестр ключевых чисел](reports/research-20261104/fact-ledger-v9/verified-facts.md)
связывает 152 показателя с точным полем хешированного источника, единицей и
ограничениями. Проверка и генерация: `.venv/bin/python -m scripts.check_research_facts --out runs/NEW_NAME`.

[Формальные условия гарантий доступности](docs/availability_invariants_2026-11-04_ru.md)
разделяют отсутствие ложного скрытия и границу K−1 ложной доступности. Расширение
с неполными вердиктами проверено на 64 состояниях и 403 переходах; ложные
подтверждения и перенос при unknown дают контрпримеры. Проверка этого этапа:
1163 passed на 418f58a; результат последнего полного прогона приведён ниже.

[Символическая проверка условий для произвольного K](docs/symbolic_availability_verification_2026-11-04_ru.md):
шесть условий перехода проверены Z3 над неограниченными Int с отдельными
SAT-проверками предпосылок. Формулы и proof objects сохранены; проверка
production-кода независимым proof kernel не заявляется.

Новые результаты автономного development-этапа:

- [Слепой AI-пилот](docs/ai_parent_pilot_2026-11-04_ru.md): 24 исходных claims и 12 контролей; сохранены независимые контексты, исходные ответы и ограничения.
- [Соответствие модели коду](docs/model_engine_translation_2026-11-04_ru.md): 499 проверенных переходов и независимый аудит записей.
- [Исправление class-global](docs/class_global_binding_fix_2026-11-04_ru.md): устранён пропуск неоднозначности в индексаторе, обновлены версии кэшей и проверены реальные Git replay fixtures.
- [Replay реальной истории Click](docs/real_structural_replay_2026-11-04_ru.md): 24 фиксированных claims, 112 наблюдений на вариант; 8/13/112/112 дочерних проверок при одинаковой доступности. Восемь отрицательных наблюдений относятся к одному изменению аннотации одного claim; это development-результат.
- [Расширение Click через merge-коммиты](docs/real_first_parent_replay_2026-11-04_ru.md): 36 переходов; прежние 448 записей воспроизведены. Добавленные 176 наблюдений на вариант все supported, поэтому новых случаев обнаружения устаревания нет.
- [Новая development-когорта Packaging](docs/packaging_development_replay_2026-11-04_ru.md): 24 новых утверждения, 69 переходов, два эпизода изменения аннотационных сигнатур. Проверок 28/71/552/552 при одинаковой доступности; 24 отрицательные строки включают два первых случая и 22 повтора. Сохранён [проверенный офлайн-корпус 72 снимков](reports/research-20261104/packaging-offline-corpus-v1/README.md).
- [Цена переноса отрицательного ответа](docs/negative_structural_carry_cost_2026-11-04_ru.md): три реализации сокращают число проверок, но увеличивают CPU-время на закреплённых авторских историях. Отдельная регистрация неизменных входов также не окупилась; все результаты и независимые аудиты сохранены.

Последняя полная проверка: [1694 passed, без skips, Ruff и mypy на fe07667](reports/opencode-readable-full-verification-20261106/checks.json). Все Docker-тесты включены; 54 production-файла прошли проверку типов. Снимки исходников до и после совпали. Проверка корректности не заменяет отдельные замеры скорости и памяти. Исторический PDF v10 сохраняет результаты своего прежнего среза.

## Practical audit, November 15

The [new practical audit](reports/practical-20261115/README.md) retains a failed
local optimization gate and adds a prospective durable task runner with crash
recovery and explicit unknown usage. Historical logs could not reconstruct exact
replay inputs. No new general model-level CAMI advantage is established; the
existing Python search remains the default.

The [completed follow-up comparison](reports/practical-complete-20261115/README.md)
ran all 72 preregistered sessions on 12 tasks. Both plain and CAMI passed 36/36
quality checks. Across paired task means, CAMI took 11.25% longer and used 4.78%
less noncached token work, failing the required 10% improvement in both metrics.
CAMI is therefore not recommended by default for this fresh-memory workload.
The corrected local comparison also rejected its candidate under its full gate;
Python remains the implementation language.

Use [`cami task`](integrations/opencode/TASK_SESSION.md) for ordinary OpenCode
tasks with automatic input snapshots, visible responses, durable usage records,
and recovery after interruption. The installed command has been checked with
real model access. Failed calls retain known usage components; missing usage
remains explicit. Historical missing inputs are not reconstructed.
