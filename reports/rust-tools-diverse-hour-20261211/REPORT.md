# Неполная серия: остановка из-за ошибки метаданных допуска

Итог: запрошенные 20 попыток не выполнены. Сохранены 12 завершённых попыток (по 6 на вариант), восемь не запускались. Серия остановлена из-за ошибки подготовки эксперимента; вывода о превосходстве нет.

Для boltons-slug-limit исходный допуск записал 18 проверок, затем автор завершил грейдер с 20 проверками до заморозки. Заморозка закрепила финальные байты, но не связала с ними запись допуска. Оба кандидата фактически прошли 20 семантических и 33 канонических теста, однако неизменённая обёртка требует 18 и выставила quality=false. Это ложный отказ метаданных, а не наблюдаемый провал решения модели. Я не обеспечил привязку допуска к окончательному грейдеру. Исходные результаты, грейдеры, протокол и продукт сохранены.

Замороженные wrapper-оценки: native 5/6 выполненных, Rust 5/6; по одной ошибочной метке и по 4 незапущенных задачи. Исходные семантические и канонические результаты грейдера положительны для 6/6 выполненных в каждом варианте. Это не результат 10/10. Ни один кандидат не переоценивался после остановки.

Таблицы ниже сохраняют все исходные попытки, шесть наблюдаемых пар и четыре пары с неизвестными отношениями. Медианы и диапазоны относятся только к неполной исходной серии; они не заменяют запланированный итог по десяти задачам. Задачи не исключались по исходам, новых платных попыток не было.


Выполнено 12 из 20 запланированных попыток; завершено операционно 12. Пять Python-репозиториев, десять новых независимых задач, одна попытка на задачу и вариант. Устойчивое превосходство не установлено этим дизайном.

Замороженная сводка сохраняет 5 положительных wrapper-меток из 10 плановых на вариант; фактически выполнены 6, детали ложного отказа и незапущенных задач указаны выше. Нормализованные наблюдаемые токены (включая cache read/write): 1,499,384; неизвестные расходы не заменяются нулём. Денежная экономия не оценивалась.

Протокол SHA256 `c9a504842f8a60d85678873d94a283668820ab90e33a0f8a053615741503fb38`. Product seal SHA256 `733456cbcfeed16c5501210ae9cfbc9fdd4c631ea1440a0d294cc41c6ad527bb`. Образ `sha256:48d217b06a6faa1e0fb66126cdc54b539a04e748056722299e66b225655d93aa`.

| Задача | Репозиторий | native | Rust | Rust/native время | Rust/native токены |
|---|---|---:|---:|---:|---:|
| mi-split-empty | more-itertools | 1 | 1 | 0.712 | 0.909 |
| mi-interleave-fill | more-itertools | — | — | — | — |
| boltons-path-snapshot | boltons | — | — | — | — |
| boltons-slug-limit | boltons | 0 | 0 | 0.976 | 0.868 |
| sorted-count-range | sortedcontainers | 1 | 1 | 0.629 | 0.461 |
| sorted-rename-key | sortedcontainers | 1 | 1 | 0.869 | 0.556 |
| ordered-pop-index | ordered-set | 1 | 1 | 0.971 | 0.783 |
| ordered-move-end | ordered-set | — | — | — | — |
| pathspec-tree-subdir | pathspec | — | — | — | — |
| pathspec-copy | pathspec | 1 | 1 | 0.726 | 0.488 |

Парные отношения считаются по каждой задаче с равным весом; медиана отношений не является отношением медиан групп.
Время: парная медиана Rust/native 0.797, диапазон 0.629–0.976; 6 пар. Диапазон медиан при исключении одного репозитория: 0.726–0.869. Это чувствительность по пяти кластерам, не надёжный доверительный интервал.
Токены: парная медиана Rust/native 0.669, диапазон 0.461–0.909; 6 пар. Диапазон медиан при исключении одного репозитория: 0.556–0.825. Это чувствительность по пяти кластерам, не надёжный доверительный интервал.

Полное время включает копирование исходников/Git, запуск контейнера, авторизацию, модель и инструменты, фиксацию исходников, внешнюю оценку и очистку, а также индивидуальную сеть и proxy. Подготовка задач и сборка общего образа исключены. Все ошибки, незавершённые попытки и качества сохранены в receipt.json; успешные попытки отдельно не отбирались. При разном качестве временные отношения не доказывают преимущество.

| Попытка | Статус | Качество | Полное время, с | Токены | Перекрытие, с |
|---|---|---:|---:|---:|---:|
| 01-pathspec-copy-native | complete | 1 | 134.831 | 274297 | 100.151 |
| 01-pathspec-copy-rust | complete | 1 | 97.845 | 133919 | 100.151 |
| 02-sorted-rename-key-rust | complete | 1 | 98.935 | 77719 | 90.135 |
| 02-sorted-rename-key-native | complete | 1 | 113.901 | 139727 | 90.135 |
| 03-mi-split-empty-native | complete | 1 | 140.840 | 104080 | 102.233 |
| 03-mi-split-empty-rust | complete | 1 | 100.219 | 94628 | 102.233 |
| 04-sorted-count-range-rust | complete | 1 | 66.181 | 54191 | 58.095 |
| 04-sorted-count-range-native | complete | 1 | 105.154 | 117578 | 58.095 |
| 05-boltons-slug-limit-native | complete | 0 | 78.482 | 89719 | 70.104 |
| 05-boltons-slug-limit-rust | complete | 0 | 76.617 | 77847 | 70.104 |
| 06-ordered-pop-index-rust | complete | 1 | 93.697 | 147378 | — |
| 06-ordered-pop-index-native | complete | 1 | 96.522 | 188301 | — |
| 07-pathspec-tree-subdir-native | unrun | — | — | неизвестно | — |
| 07-pathspec-tree-subdir-rust | unrun | — | — | неизвестно | — |
| 08-mi-interleave-fill-rust | unrun | — | — | неизвестно | — |
| 08-mi-interleave-fill-native | unrun | — | — | неизвестно | — |
| 09-boltons-path-snapshot-native | unrun | — | — | неизвестно | — |
| 09-boltons-path-snapshot-rust | unrun | — | — | неизвестно | — |
| 10-ordered-move-end-rust | unrun | — | — | неизвестно | — |
| 10-ordered-move-end-native | unrun | — | — | неизвестно | — |

Канонические тесты сохранены из полного Git-экспорта каждого репозитория. Грейдер запускает явно закреплённые поднаборы: все ожидаемые nodeid и количества приведены в протоколе, фактические — в receipt.json. Это не заявление о полном suite каждого проекта. Допуск в реальном offline-образе требует отрицательный исходник и положительное эталонное решение; обе версии также проходят выбранные канонические тесты. Импорт должен происходить из оцениваемого production package. Тесты кандидата не используются как внешняя истина.

| Задача | Выбранные pytest аргументы | Канонических тестов | Закреплённое ожидаемое количество проверок (для slug устарело) |
|---|---|---:|---:|
| mi-split-empty | `["tests/test_more.py::SplitAtTests", "tests/test_more.py::InterleaveLongestTests", "tests/test_more.py::InterleaveTests"]` | 10 | 14 |
| mi-interleave-fill | `["tests/test_more.py::SplitAtTests", "tests/test_more.py::InterleaveLongestTests", "tests/test_more.py::InterleaveTests"]` | 10 | 11 |
| boltons-path-snapshot | `["tests/test_iterutils.py"]` | 58 | 17 |
| boltons-slug-limit | `["tests/test_strutils.py"]` | 33 | 18 |
| sorted-count-range | `["tests/test_coverage_sortedlist.py", "tests/test_coverage_sortedkeylist_negate.py", "tests/test_coverage_sortedkeylist_modulo.py"]` | 182 | 306 |
| sorted-rename-key | `["tests/test_coverage_sorteddict.py"]` | 58 | 25 |
| ordered-pop-index | `["-o", "addopts=", "test/test_ordered_set.py"]` | 30 | 368 |
| ordered-move-end | `["-o", "addopts=", "test/test_ordered_set.py"]` | 30 | 85 |
| pathspec-tree-subdir | `["tests/test_01_util.py", "tests/test_05_pathspec.py::CustomPatternBackendTest", "-k", "not test_03_subdir_4_case_insensitive_root"]` | 56 | 44 |
| pathspec-copy | `["tests/test_01_util.py", "tests/test_05_pathspec.py::CustomPatternBackendTest", "-k", "not test_03_subdir_4_case_insensitive_root"]` | 56 | 47 |

Фазы (медианы, секунды): source_copy_and_git_seconds=0.088, container_launch_seconds=0.239, credential_transfer_seconds=0.830, worker_inclusive_seconds=94.507, container_cleanup_seconds=0.169, startup_seconds=1.850, agent_interval_seconds=91.950, server_cleanup_seconds=0.119, episode_finalization_and_grading_seconds=1.447. Основной наблюдаемый ограничитель следует из этих фаз и записей инструментов; время ожидания модели/провайдера входит в клиентский интервал. Из этих данных нельзя приписать разницу CPU или самому Rust. Профилирование и дополнительный платный прогон не проводились в сокращённом бюджете.

Ресурсы: {"samples": 329, "minimum_available_bytes": 1140551680, "minimum_free_disk_bytes": 18981187584, "max_concurrent_attempts": 2}. На общем хосте два CPU, workers ограничены CPU=1 и памятью 1200 MiB каждый; максимум два одновременных model attempts. Порядок задач задан seed 20261211, первый стартующий вариант чередуется; фактическое перекрытие записано для каждой попытки. Общая нагрузка и конкуренция у провайдера остаются ограничением. Service tier для каждого assistant message сохранён, неизвестные поля не додумываются.

Автоматическая компактация включена у обоих вариантов. Plugin readiness, реальные retention audit events и записи compaction/summary сохранены для каждой попытки в receipt.json. Настройка сама по себе не доказывает активацию; ниже приводятся наблюдаемые события.

Оценщик и авторы задач отделены от автора продукта внутри агентного процесса; это не независимая сторонняя организация. Только Python и небольшие изменения API/поведения, без многоязычного вывода, длинных контекстов, принудительной компактации, абляций и платной репликации. Десять задач и пять кластеров с одной попыткой не дают заявления о стабильном превосходстве или универсальной эффективности.

Остановка: {"created_at": "2026-12-11T12:15:16.769783+00:00", "reason": "Evaluation admission integrity failure: final pinned boltons-slug-limit grader executes20 checks on successful candidates, but admission used18 and frozen expected_acceptance_checks18. Author finalized grader during central admission, before freeze. No post-result grader/count edits permitted.", "controller_pid": 3657118, "controller_action": "SIGSTOP to prevent any new attempt starts. Already active wave6 allowed to terminate naturally for complete cost and cleanup capture; no new attempts.", "evidence": ["experiments/rust-tools-diverse-hour-20261211/admission/boltons-slug-limit/reference/outcome.json", "runs/rust-tools-diverse-hour-20261211/sealed/protocol.json", "runs/rust-tools-diverse-hour-20261211/05-boltons-slug-limit-native/attempt/episode/1/grade-result.json", "runs/rust-tools-diverse-hour-20261211/05-boltons-slug-limit-rust/attempt/episode/1/grade-result.json"], "frozen_hash": "c9a504842f8a60d85678873d94a283668820ab90e33a0f8a053615741503fb38"}. Проверка целостности и подробная сверка: verification.json. Воспроизведение: experiment/study.py admit → freeze → preflight → run, затем analyze.py; существующие каталоги попыток запрещают повторный запуск. Перед любым новым платным запуском нужен новый заранее утверждённый протокол.

Дополнительная проверка фактической конфигурации и очистки: все наблюдаемые assistant-модели и session binding совпадают с openai/gpt-6.1-sol, variant=high: True.
Статусы retention по реальному полю status: {"no-op": 54}. Причины: {"no closed previous user turn": 54}. Compaction/summary сообщения: {"native": 0, "rust": 0}.
Все ресурсы, названные в собственных launch/network ownership receipts, отсутствуют: True. Эталонные решения также сверены с закреплёнными inventory: True.
Суммарные и групповые показатели (не заменяют парную медиану): {"native": {"full_workflow_seconds_total": 669.7294031893834, "full_workflow_seconds_median": 109.52774297399446, "full_workflow_seconds_range": [78.48225243669003, 140.83953990973532], "normalized_tokens_total": 913702, "normalized_tokens_median": 128652.5, "normalized_tokens_range": [89719, 274297], "attempts_with_time": 6, "attempts_with_usage": 6, "failed_tool_calls": 1, "failed_commands": 7, "assistant_messages": 59}, "rust": {"full_workflow_seconds_total": 533.4940258245915, "full_workflow_seconds_median": 95.77079021790996, "full_workflow_seconds_range": [66.18129553925246, 100.21944193728268], "normalized_tokens_total": 585682, "normalized_tokens_median": 86237.5, "normalized_tokens_range": [54191, 147378], "attempts_with_time": 6, "attempts_with_usage": 6, "failed_tool_calls": 1, "failed_commands": 3, "assistant_messages": 54}}. Полное календарное время расписания попыток 640.244181056 с; сумма времен параллельных workflows отличается от календарного времени.
Медианы фаз по вариантам: {"native": {"source_copy_and_git_seconds": 0.09723529033362865, "container_launch_seconds": 0.24006054317578673, "credential_transfer_seconds": 0.8010527407750487, "worker_inclusive_seconds": 104.90040733618662, "container_cleanup_seconds": 0.14627539832144976, "startup_seconds": 1.7587129604071379, "agent_interval_seconds": 102.64387617213652, "server_cleanup_seconds": 0.11744362721219659, "episode_finalization_and_grading_seconds": 1.444895014166832}, "rust": {"source_copy_and_git_seconds": 0.07873498927801847, "container_launch_seconds": 0.22758021345362067, "credential_transfer_seconds": 0.8304411307908595, "worker_inclusive_seconds": 92.19878418603912, "container_cleanup_seconds": 0.2294740155339241, "startup_seconds": 1.8917478355579078, "agent_interval_seconds": 89.7958657531999, "server_cleanup_seconds": 0.13184420065954328, "episode_finalization_and_grading_seconds": 1.490795989986509}}.
Ошибки внутренних инструментов и ненулевые коды команд также сохранены по каждой попытке и суммированы выше; они не исключают попытку из времени или расхода. Качество определяется внешним грейдером.
CPU и память контейнеров сверены по cgroup-before/after; записи cpu_seconds, throttled_seconds, memory.peak и memory.events приведены в verification.json. Это позволяет отличить вычисление на хосте от полного клиентского ожидания, но не определяет скрытую работу провайдера.
Аудит дополнен после заморозки отдельным audit_details.py (SHA256 bed311493f93f00a525f9da19bac661097e57202f658157b15210107da52e6e0); он не меняет первичные метрики, задачи, оценивание или расписание. Все исходные audit events сохранены.

Остановка и восстановление: SIGSTOP запретил новые старты контроллера; обе уже начатые попытки завершились самостоятельно, с exit_code 0, полными usage и cleanup receipts. После этого остановленный контроллер завершён. Его исходный progress сохранён как progress-controller-at-stop.json; итоговый progress дополняет последние две записи из неизменённых result receipts. Точные timestamps процесса-обёртки для этих двух записей неизвестны; интервалы основного workflow отдельно восстановлены из start.json и monotonic timing.json, метод раскрыт в verification.json.

Временная последовательность UTC: допуск slug 12:00:39.413; запись финального грейдера 12:00:48.214; заморозка 12:01:13.855; начало платного исполнения 12:02:55.189. Ошибка возникла до платных запусков; изменения продукта или грейдера после результатов не выполнялись.

Наблюдаемый основной интервал — работа/ожидание модели и провайдера: медиана agent_interval_seconds около 102,64 с у native и 89,80 с у Rust; медиана CPU контейнера около 8,39 и 8,35 с, суммарных инструментов около 5,12 и 4,98 с. Внешняя оценка около 1,5 с. Точный скрытый ограничитель, очередь и вычисление провайдера по этим данным неразделимы; причинный вывод о CPU/Rust не делается.

Статус проверки серии: целостность замороженных файлов подтверждена, но соответствие admission→final grader не подтверждено и для slug опровергнуто. Поэтому общий статус эксперимента — неполный, с ошибкой допуска. Положительные значения отдельных технических checks в verification.json не означают валидность всей серии.
