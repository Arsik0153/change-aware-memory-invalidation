# Потолок сокращения модельных раундов: старые 20 сессий 11 декабря

Разбор только замороженного `parent-final/receipt.json`: 10 native и 10 Rust. Новых моделей, Docker, сборок и чтения заданий/результатов 12 декабря нет. Исходные свидетельства не изменялись. В JSON нет команд, символов, путей исходников, патчей, тела исходного кода или рассуждений; только агрегаты и хеши входов.

| Наблюдаемый агрегат по 10 сессиям | Native | Rust |
|---|---:|---:|
| assistant_rounds | 90 | 96 |
| preedit_acquisition_only_rounds | 25 | 37 |
| all_rounds_before_first_mutation | 35 | 38 |
| serial_linked_read_calls | 41 | 6 |
| serial_read_only_round_candidates | 4 | 6 |
| serial_declaration_read_only_round_candidates | 0 | 2 |
| serial_physical_range_overlap_locations | 9 | 16 |
| serial_links_involving_shell | 0 | 25 |
| postedit_reread_calls | 1 | 0 |
| postedit_git_diff_source_calls | 2 | 4 |
| postedit_read_only_round_candidates | 1 | 0 |
| postedit_reads_inside_patch_hunks_calls | 0 | 0 |
| identical_validation_without_known_edit_calls | 0 | 0 |
| identical_validation_only_round_candidates | 0 | 0 |
| failed_validation_then_edit_then_validation_sequences | 5 | 3 |
| adjacent_edit_validation_round_candidates | 9 | 14 |
| identical_displayed_line_copies | 6 | 43 |
| identical_line_copies_involving_shell | 6 | 18 |
| source_calls_with_attributed_lines | 66 | 21 |
| shell_source_location_calls_parsed | 2 | 22 |
| patch_argument_bytes | 56980 | 54120 |
| patch_added_payload_bytes | 47430 | 43930 |
| patch_context_deleted_payload_bytes | 5917 | 6176 |

| Медиана времени, с | Native | Rust |
|---|---:|---:|
| user_wait_seconds | 89.9350 | 89.3110 |
| tool_union_seconds | 3.8265 | 3.9790 |
| non_tool_wait_seconds | 81.6005 | 73.8630 |
| patch_argument_emission_dispatch_seconds | 28.0880 | 27.6865 |
| patch_execution_seconds | 0.0465 | 0.0655 |
| validation_only_non_tool_envelope_seconds | 6.0840 | 9.3300 |
| adjacent_edit_validation_non_tool_seconds | 2.2010 | 5.0830 |
| patch_argument_dispatch_share_wait | 0.3341 | 0.3228 |
| patch_round_non_tool_envelope_seconds | 42.2235 | 40.3350 |
| seconds_until_first_mutation | 52.0025 | 45.5185 |

| Условное удаление полных наблюдаемых конвертов раундов; медиана множителя к собственной стороне | Native | Rust |
|---|---:|---:|
| preedit_all_rounds_oracle | 1.193× | 1.211× |
| preedit_acquisition_oracle | 1.111× | 1.211× |
| serial_discovery_read_collapse | 1.000× | 1.021× |
| declaration_hit_read_collapse | 1.000× | 1.000× |
| postedit_source_receipts | 1.000× | 1.000× |
| identical_validation_no_known_edit | 1.000× | 1.000× |
| serial_plus_postedit | 1.010× | 1.021× |
| preedit_oracle_plus_postedit | 1.152× | 1.211× |
| edit_validation_composition | 1.032× | 1.081× |
| preedit_oracle_plus_edit_validation_composition | 1.183× | 1.276× |
| preedit_oracle_plus_zero_patch_argument_lag | 1.758× | 2.043× |

Это **не смоделированные победы**: удаляются наблюдаемые интервалы при нулевой цене замены и неизменном остальном ходе. Oracle до правки предполагает заранее доступные правильные сведения и не доказывает, что явных ссылок пользователя достаточно. Вызовы параллельных инструментов не превращены в отдельные модельные раунды. Совпадение места поиска/чтения не доказывает причинную необходимость, полноту или релевантность.

Доля повторно выданных одинаковых строк в прокси исходных байтов: native 0.1%, Rust 0.7%. Это не доля токенов провайдера: сериализованные модельные запросы отсутствуют. Учитываются только надёжно атрибутированные Read/context, простой shell-reader и текущая сторона git diff; это нижняя наблюдаемая выборка, не весь shell-вывод. Grep/rg дают связи мест/диапазонов, а не доказательство одинаковых исходных байтов. Отдельно учтены совпадения с участием shell. Полный hash файла подтверждён только там, где он присутствует в Rust-метаданных.

created→ran у patch — наблюдаемое окно передачи аргументов и диспетчеризации, включающее ожидание; считать его чистой генерацией/рассуждением нельзя. ran→completed — исполнение patch. Остаток пользовательского ожидания также включает очередь, транспорт и накладные расходы.

Проверочные циклы не объявляются лишними: failed validation→edit→validation часто подтверждает исправление реального дефекта. Повтор одной команды без известной правки — лишь кандидат; внешнее состояние и разные цели проверки могут быть существенны.

Oracle-устранение выбранных acquisition-only раундов даёт для Rust медиану 1.211× и максимум 1.349× к его собственному времени; 2× не достигается ни в одной из 10 сессий даже при нулевой цене замены. К зафиксированному native медиана условного Rust/native остаётся 0.832. Это не потолок любых будущих изменений: сохранены генерация правок, проверки и остальные задержки.

Более щедрый preedit_all_rounds_oracle удаляет вообще все модельные раунды до первого mutation, включая статусы/прочие действия: медиана Rust 1.211×, максимум 1.349×; число случаев 2×: 0/10. Он также оставляет генерацию самой правки и дальнейшую работу. Это наиболее широкий проверенный здесь начальный oracle, а не осуществимость автопоиска по пользовательскому тексту.

**Наибольший наблюдаемый резерв среди acquisition-механизмов — разрешённая пользователем точная выдача до первой генерации**, а не дополнительная полировка времени инструментов или receipts после правки. Реализуемый вариант должен иметь строгую границу разрешений, AGENTS/instruction parity и видимое происхождение данных; если установленный API этого не даёт, его нельзя выпускать ради достижения численного ориентира. Ни один подсчёт здесь не доказывает заявленные 2× и 50% токенов.

**Следующая практическая гипотеза после безопасной выдачи до первого запроса — последовательная композиция native edit→уже выбранная validation без промежуточного модельного планирования**, с сохранением всех фактических проверок, native-разрешений, hooks и истории. У Rust найдено 14 непосредственно соседних validation-only раундов после правки; их немодельное исполнение не удаляется. Условное удаление только нетуловой части этих раундов даёт медиану 1.081×; вместе с oracle-выдачей до правки — 1.276×. Это измеримый кандидат, но не обещание 2×: выбор проверки может зависеть от результата правки.

У всех Rust-сессий есть native patch: 22 вызова; медиана created→ran 27.69 с. Однако 81.2% байтов patch-аргументов — добавляемый новый payload, а повторённый старый/контекстный payload составляет только 11.4%. Одно удаление рамок/старого текста не устраняет основную генерацию нового кода/тестов; число байтов не позволяет пропорционально вычесть время или токены.

Совместный столбец preedit_oracle_plus_zero_patch_argument_lag — намеренно чрезмерный потолок: он бесплатно удаляет и всю раннюю выдачу, и всё окно аргументов/диспетчеризации patch, включая обязательную генерацию нового кода. Это не реализуемый прогноз. Отдельно измеренный validation-only non-tool envelope обозначает возможный резерв последовательного edit→validate без промежуточного модельного планирования; сами проверки и разбор ошибок остаются обязательными.

Для этой гипотезы нужны точные эквивалентные правки, неизменные проверки разрешений и tool hooks/история, сохранение локальных AGENTS-инструкций, отсутствие скрытого исходного контекста и парное измерение полных токенов/времени/качества. Трассы не оправдывают приоритет простых post-edit source receipts: явных повторных Read/code_read по изменённому файлу у Rust нет; отдельные показы git diff посчитаны отдельно, их проверочные команды не удаляются. Низкое новое дублирование строк также не доказывает малый повтор истории: без конечных provider bodies он не измерен.

Воспроизведение: `python3 reports/rust-tools-2x-dec12/rounds/analyze.py`. Скрипт проверяет 20 message SHA из старой квитанции до/после и пишет только рядом с собой.

Ограничения:

- One old authored observation per arm/task; no prospective efficacy or causal attribution.
- Only tool parts, timestamps, usage counters and location/source-line metadata are analyzed; no prompts, reasoning or raw bodies are emitted.
- Unknown/mixed shell commands remain outside strict removable-round credit. Directory/grep/rg output parsing is conservative; unmatched discovery edges are missed.
- Native and simple-shell lines are compared as displayed text after line-ending normalization, not certified original physical bytes. Source-line bytes are a proxy, not wire bytes or tokens.
- No final serialized provider bodies: source-history replay, true prefix-cache effects and billable savings cannot be established.
- Post-edit reads may be necessary for verification; validation can reveal real defects. Identical tests can depend on external state. Candidate counts do not authorize deleting work.
- Timing is saved wall-clock trace time, not isolated inference/CPU/queue measurement; patch generation and waiting cannot be separated further.
- Bounds ignore acquisition replacement cost and possible downstream changes; not predictions or a route-specific 2x guarantee.
