# Завершённое сравнение: 10 декабря 2026

Пользователь отдельно разрешил закончить сравнение после прежнего censored Native.
Ровно одна новая симметричная native → Rust pair завершена; новых итераций,
платных повторов и изменений продукта в этом scope не делать.

[Отчёт](../reports/rust-tools-retention-completion-20261210-v2/REPORT.md),
[HTML](../reports/rust-tools-retention-completion-20261210-v2/report.html),
[PNG](../reports/rust-tools-retention-completion-20261210-v2/chart.png),
[независимый аудит](retention_completion_independent_audit_2026-12-10.json).

Оба варианта прошли все три cumulative snapshots: 91, 182, 273 assertions
и по два canonical upstream tests. Полный workflow с сетью: Native 680.812 s,
Rust 540.812 s; Native/Rust 1.258870×, снижение времени 20.563681%.
Нормализованные общие токены: 698 408 против 498 977; Native/Rust 1.399680×,
снижение 28.555085%. Это наблюдение одной authored pair. Цель 2× не достигнута;
tool-attributable tokens отдельно не наблюдаются.

Одинаковые frozen Requests BASE, три public prompts, gpt-6.1-sol#high,
runtime image, release binary и настройки сохранились. На каждый episode:
1800 s, 2 000 000 observed tokens, 64 шага на turn. Protocol SHA-256:
`cc40b204a0d020d43eb7776cce3d92c7d6773c034ccabcfc26e51a4dcc71a073`.
Rust release SHA-256:
`85798075ce197d3e53e7825bf38e696d5647963ff462136abcbc301fe57860a3`.
Продукт и существующий measurement harness не менялись.

Fresh session/workspace на вариант, без сброса между turn. Grading только после
удаления соответствующего worker. Никаких oracle/reference/future prompts в worker.
Все 27 Native и 25 Rust assistant IDs учтены один раз. Формула:
`input + output + reasoning + cache.read + cache.write`. Полнота относится к
экспортированной нормализации OpenCode: отсутствующие/nonfinite raw provider
fields могут нормализоваться в ноль. Денежный счёт и hidden retries неизвестны.

Native: 0 tool errors, один неудачный optional black check (black отсутствует).
Rust: 0 tool errors, один shell с двумя ошибками собственных test mocks; агент
исправил mock и повторил suite до 290 passed. Все затраты сохранены.
Rust retention: 25 callbacks, 15 projections, 10 обычных no-op, два archive refs,
0 recall calls. Context-hook audit не равен записи paid provider serialization.

Прежняя пара неизменна в `reports/rust-tools-retention-20261210-v1`:
Native 2/3, ≥764 841 tokens с отсутствующим usage последнего aborted assistant;
Rust 3/3, 549 433 tokens. Прежняя цена ≥1 314 274 tokens и 1275.420 s workflow
указана отдельно. Старый Native нельзя честно продолжить: private DB удалена,
T3 terminal snapshot нет. Его затраты не обнулены и не смешаны с новой paired ratio.

Raw evidence: `runs/rust-tools-retention-completion-20261210-v2`.
Переносимый архив: `output/rust-tools-retention-completion-20261210-v2-evidence.tar.gz`;
точный hash и inventory находятся в новом receipt. Старые артефакты и чужие
output-файлы не трогать. Оба worker/private state и собственные сети удалены.
Мониторинг RAM/disk/load каждые 5 s не встретил guards 768 MiB / 5 GiB.

Для пересчёта отчёта без модели:
`python3 reports/rust-tools-retention-completion-20261210-v2/make_report.py`.
Не запускать `control.py run` снова: он намеренно отвергает повторное использование.
