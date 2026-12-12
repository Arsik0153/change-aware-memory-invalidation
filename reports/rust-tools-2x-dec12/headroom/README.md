# Резерв ускорения: 20 старых сессий 11 декабря

Автономная диагностика для разработки; продукт, старые свидетельства и измерительный стенд не менялись. Новых моделей и сборок нет.

Устранение всей наблюдаемой задержки Rust-чтения/поиска вместе с ожиданием диспетчеризации и целыми shell-вызовами исследования даёт медианно лишь 1.034× ускорения текущего варианта. Медиана нижней границы Rust/native остаётся 0.9437, далеко от 0,5.
Граница предполагает неизменность всех остальных действий. Она ограничивает выигрыш от ускорения вызовов, но не от сокращения модельных раундов.

| Медиана по 10 сессиям стороны | Native | Rust |
|---|---:|---:|
| assistant_rounds | 9.0000 | 9.5000 |
| retrieval_rounds | 3.5000 | 4.0000 |
| tool_union_seconds | 3.8265 | 3.9790 |
| retrieval_union_seconds | 0.1975 | 0.1240 |
| retrieval_with_dispatch_union_seconds | 0.4105 | 2.6610 |
| non_tool_user_wait_seconds | 81.6005 | 73.8630 |
| tool_union_share_user_wait | 0.0444 | 0.0504 |
| seconds_until_first_edit | 52.0025 | 45.5185 |
| preedit_token_share_lower | 0.1725 | 0.2230 |
| preedit_token_share_inclusive_upper | 0.3333 | 0.3443 |
| cache_read_share | 0.7213 | 0.7326 |
| history_replay_opportunity_factor | 5.3472 | 5.7336 |
| zero_retrieval_max_speedup | 1.0048 | 1.0341 |
| zero_all_tool_execution_max_speedup | 1.0422 | 1.0487 |

| Задача | Раунды N/R | Полное время Rust/native | Граница после устранения задержки Rust-чтения/поиска |
|---|---:|---:|---:|
| boltons-path-snapshot | 7/8 | 1.0547 | 1.0189 |
| boltons-slug-limit | 9/9 | 0.9762 | 0.9477 |
| mi-interleave-fill | 8/11 | 1.2046 | 1.1538 |
| mi-split-empty | 9/10 | 0.7116 | 0.7022 |
| ordered-move-end | 7/7 | 1.1250 | 1.1024 |
| ordered-pop-index | 11/10 | 0.9707 | 0.9396 |
| pathspec-copy | 12/10 | 0.7257 | 0.6812 |
| pathspec-tree-subdir | 9/16 | 1.2189 | 1.1381 |
| sorted-count-range | 9/7 | 0.6294 | 0.5941 |
| sorted-rename-key | 9/8 | 0.8686 | 0.8552 |

`result.json` содержит все 20 строк, объединённые интервалы, категории shell-вызовов, расход до первой правки и хеши источников.
`category_union_seconds` могут пересекаться; складывать категории нельзя. Граница чтения/поиска щедро удаляет весь исследовательский shell-вызов и ожидание диспетчеризации.

`cache_read_share` — наблюдаемый расход чтения кэша, не точная атрибуция повторённых токенов инструментов. `history_replay_opportunity_factor` — лишь возможность повторной передачи нормализованных сырых байтов содержимого инструментов, без схем.
Границы доли токенов до первой правки: завершённые до неё раунды / с включением всего первого раунда правки; точного разделения внутри раунда нет. Все shell-команды здесь однострочные без перенаправления вывода; записи исходников через shell не обнаружены. Создание/очистка временных каталогов не считается правкой кода.

Медиана объединения всех интервалов инструментов: 3,8265 с у native и 3,9790 с у Rust; длинные тестовые вызовы дают максимум 56,72/31,677 с. Остаток ожидания пользователя не является чистым CPU модели: там также очередь, транспорт, генерация аргументов и накладные расходы.
Суммарная доля чтения кэша: 77.44% native, 74.48% Rust. Без сериализованных запросов нельзя отделить повторённые ответы инструментов от системного/пользовательского текста и схем.

Изменение с достаточным потенциальным масштабом должно сокращать раунды или повторный контекст во всём эпизоде. Перспективны согласованный пакет поиска/чтения/правки, частичные результаты без потери успешных элементов, справедливое распределение бюджета и компактная проверяемая передача уже полученных фактов. Сокращение активной истории требует точного восстановления и отдельной проверки качества. Это гипотезы; старые трассы не доказывают их эффект.
Простая полировка задержки чтения недостаточна. Число раундов Rust уже не меньше native, а большая часть токенов приходит после первого раунда правки. Сжатие контекста не срабатывало, старые обмены политикой сохранения истории не удалялись; эффективность существующего межходового механизма на этих одноходовых задачах не проверена.

Воспроизведение: `python3 reports/rust-tools-2x-dec12/headroom/analyze.py`.

Ограничения:

- Old authored Python tasks, one observation per arm; original admission race and post-start continuation remain.
- Tool timestamps are saved OpenCode wall-clock milliseconds, not a new monotonic trace; provider and CPU time are not isolated.
- Non-tool time includes inference, queue, transport, tool-argument generation and runtime overhead; it is not pure model CPU or active human time.
- Shell inspection classification uses visible command syntax; whole mixed inspection/status call is counted generously as retrieval, not causally proven fallback.
- Zero-latency floors hold all other behavior fixed; fewer rounds could change behavior, so these are Amdahl-style local bounds, not predicted optimized outcomes.
- Cache read is observed normalized usage, not exact repeated-tool tokens or provider cost. Cache may contain user/system/schema content too.
- Replay opportunity assumes each old normalized tool payload persists in each later round; actual provider serialization is missing. Raw byte proxy, never token claim.
- Usage cannot split within a round; before-first-edit shares are completed-round lower and inclusive-first-edit-round upper bounds.
