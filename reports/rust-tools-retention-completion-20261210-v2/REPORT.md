# Завершённое сравнение Rust integration и Native OpenCode

В этой новой завершённой паре Rust integration быстрее Native на 20.6% по полному workflow с сетью (Native/Rust 1.259×); наблюдаемых токенов меньше на 28.6% (Native/Rust 1.400×). Client span: 1.257×. Оба варианта прошли 3/3 внешних cumulative snapshots.

[HTML](report.html) · [PNG](chart.png) · [Receipt](receipt.json) · [Protocol](protocol.json) · [Независимый аудит](independent-audit.json)

| Метрика | Native | Rust |
|---|---:|---:|
| Качество cumulative snapshots | 3/3 | 3/3 |
| Полный workflow + сеть, s | 680.812 | 540.812 |
| Полный workflow без сети, s | 679.902 | 540.184 |
| Полный client span, s | 666.619 | 530.264 |
| Наблюдаемые токены | 698408 | 498977 |
| input | 29272 | 52011 |
| output | 14222 | 11593 |
| reasoning | 11074 | 8365 |
| cache.read | 643840 | 427008 |
| cache.write | 0 | 0 |
| Уникальные assistant IDs | 27 | 25 |
| Ошибки tool / shell commands | 0 / 1 | 0 / 1 |

Ровно одна новая native → Rust pair, без выбора удачной попытки. Те же frozen Requests BASE, три public prompt, gpt-6.1-sol#high, runtime image, release binary и production settings. Одна session/workspace на вариант, без reset. Одинаковые пределы на весь episode: 1800 s, 2 000 000 observed tokens, 64 шага на turn. Native сохраняет родные batching/execute и read/grep/glob; Rust использует replacement tools и working-set plugin. Shell/patch/execute доступны обоим.

Формула общего usage: `input + output + reasoning + cache.read + cache.write`. Компоненты непересекающиеся в нормализации OpenCode; каждый уникальный assistant ID суммируется один раз. Повторно переданный cached context считается снова. Tool-only attribution и денежный счёт неизвестны.

В этой паре 2× не достигнуто ни по полному времени, ни по общим наблюдаемым токенам. Исходная цель 2× по времени и tool-attributable tokens остаётся недоказанной. Это наблюдение на одном authored episode, не общее доказательство превосходства.

Все три snapshots каждого варианта оцениваются только после остановки worker: 91, 182, 273 cumulative assertions и по два canonical upstream tests. Oracle/reference/future prompts не передаются worker. Все ошибки и retries, раскрытые в raw history, сохранены; controller не повторяет попытки.

Прежняя пара сохранена отдельно: Native 2/3, ≥764 841 tokens с одним aborted usage, 674.097 s workflow; Rust 3/3, 549 433 tokens, 601.323 s. Итого прежняя цена ≥1,314,274 tokens и 1275.420 s workflow; полный token total неизвестен. Исходный Native нельзя честно продолжить: private DB удалена, usage последнего assistant отсутствует, T3 terminal snapshot нет. Эти старые затраты не входят в новую paired ratio.

Retention audit Rust: 25 callbacks, 15 projections, 10 no-op (ещё нет закрытого предыдущего turn), 2 уникальных archive refs, 0 recall calls. Audit событий context hook не заменяет запись реальных provider requests.

Provider service tier: все 27 Native и 25 Rust assistant requests имеют default в worker ledger до scrub. Отсутствие tier в sanitized messages не трактуется как отсутствие исходной телеметрии.

Сбои команд: native: не установлен необязательный formatter black; это не ошибка тестов (наблюдаемый tool span 0.054 s). rust: два собственных теста упали из-за неверной сигнатуры mock; агент исправил mock и повторил suite: 290 passed (наблюдаемый tool span 2.107 s). Все затраты включены; IDs, команды и raw excerpts сохранены в receipt.

Мониторинг RAM/disk/load каждые 5 s; guards 768 MiB available и 5 GiB free disk. native: min available 1377.6 MiB, min disk 17.21 GiB, max load1 1.62, guard events 0. rust: min available 1304.4 MiB, min disk 17.18 GiB, max load1 1.39, guard events 0.

One authored development episode, fixed native then Rust order, no repeated runs or holdout. This reports one observation and cannot establish general superiority or reproducible 2x efficacy.
Compares the Rust integration (replacement context tools plus optional working-set retention) with native OpenCode tools, not language execution speed or a retention-only causal effect.
Both use unchanged frozen runtime/configuration, optimized release, batching/native execute, model alias/effort, prompts, BASE, resource limits and oracle. Fresh session/workspace per arm, no oracle exposure or retries by the experiment controller.
Full workflow includes source copying/Git, startup, auth, all model/tool work, archive IO, capture, offline canonical grading and cleanup. Network setup/cleanup shown separately and also included in full_arm_with_network_seconds. Shared runtime/build preparation was reused and is not new per-arm work.
Client span excludes startup/auth/offline grading; includes every turn, IPC/pause/export/ACK and retention overhead. It is not interchangeable with full workflow.
Provider-normalized usage is observed, not provider-attested monetary billing. Hidden retries and exact serialized provider tool/schema token attribution remain unknown. No tool-only token reduction claim.
The pinned OpenCode normalizer maps missing or nonfinite raw provider fields to zero. usage_complete proves completeness of exported normalized session accounting, not completeness of raw-provider fields or billing.
Local session/workspace starts fresh. Remote provider prompt caches are not reset or controlled; all disclosed cache.read/cache.write components remain counted, and fixed execution order can affect latency.
Latency is the entire agent workflow with remote model requests and local tools; summed tool timings/load are descriptive. No isolated profiler run or Rust-only CPU limiter was measured.
Resource monitoring samples every five seconds; short peaks between samples may be missed. Other shared-server services remained running.

Protocol SHA-256: `cc40b204a0d020d43eb7776cce3d92c7d6773c034ccabcfc26e51a4dcc71a073`. Rust release: `85798075ce197d3e53e7825bf38e696d5647963ff462136abcbc301fe57860a3`. Evidence: [output/rust-tools-retention-completion-20261210-v2-evidence.tar.gz](../../output/rust-tools-retention-completion-20261210-v2-evidence.tar.gz), SHA-256 `9106bf1fdce702bc84991eac1f7f28a88cb57c750af686bc70c0cf7908218c08`. Raw run: `runs/rust-tools-retention-completion-20261210-v2`.

Пересчёт без модельных вызовов: `python3 reports/rust-tools-retention-completion-20261210-v2/make_report.py`; график: `uv run --no-project --with matplotlib==3.10.8 python reports/rust-tools-retention-completion-20261210-v2/plot_report.py`.
