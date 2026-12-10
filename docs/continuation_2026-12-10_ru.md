# Retention experiment завершён: 10 декабря 2026

Scope пользователя выполнен: закончить начатый working-set retention experiment,
вернуть проверенный результат и остановиться. Новую итерацию улучшений не открывать.
[Отчёт и график](../reports/rust-tools-retention-20261210-v1/REPORT.md),
[независимый terminal audit](retention_terminal_audit_2026-12-10.json).

- Рабочий checkout: `/root/apps/change-aware-memory-invalidation`, ветка
  `feature/cami-selective-context`. Чужие output-артефакты сохранять; коммитить
  точный список файлов текущего эксперимента.
- V7 завершён без доказательства 2×; оба clock scope и прежние расходы сохранены
  в отчётах, commit `1d021d6`. Не пересчитывать старые попытки.
- Chronological harness опубликован: `6e7012e`, 36 focused contracts и отдельный
  zero-model proof. Эти проверки не доказывают retention efficacy.
- Authored episode assets опубликованы: `ed2cc2f`. Host manifest:
  `experiments/retention-real-episode-20261209-v1/manifest.json`, SHA-256
  `748525ca7c8b06239f2770e21b70d6f74238a03926b39435ffa984250944569f`.
  Независимый review и editorial receipt сохранены рядом; будущие case facts,
  prompts, graders и references в worker не передавать.
- Product 0.8 опубликован: `b629df5`, Rust 55 unit + 4 stdio и Node 18 pass.
  Actual zero-model proof `attempt-14` проверил два ordinary turn, projection,
  exact archive recall после изменения live source и unchanged raw history на
  Requests image; прошлые 13 попыток сохранены. Независимый source review:
  [receipt](retention_product_review_2026-12-10.json), NO BLOCKER. Большие явно
  запрошенные recall pages могут обрезаться штатным OpenCode output cap;
  меньшие pages и continuation доступны. Live compaction/interruption races
  этим proof не проверялись.
- Controller wiring опубликован: `b4c57ef`, `11fcfb3`; 17 existing contracts,
  12 episode и 2 freeze integration tests pass. Prospective freezer фиксирует
  exact author/product/runtime pins, общий audited adapter и неизменяемый plan.
  Measurement controller `b7a498e`; frozen protocol SHA-256:
  `6b80b43c1ebeb2c8e2d5f74fc31922d0811553ca86d10d8ebed29171bf06588a`.
- Единственная разрешённая diagnostic pair native → Rust завершена: одна session
  и workspace на вариант, три последовательных turn без reset. Лимиты на весь
  episode: 900 секунд и 750 000 наблюдаемых токенов; 64 шага на turn.
- Rust: 3/3 cumulative stages PASS, 549 433 токена, 27 assistant IDs,
  complete-episode client span 591,808 с, full workflow 601,323 с.
- Native: T1/T2 PASS, остановка на token threshold во время T3; T3 без immutable
  terminal snapshot и не оценён. Известно не менее 764 841 токена и 30 assistant
  IDs, один aborted request без usage. Complete client span неизвестен;
  затраченный full workflow 674,097 с. Расходы не обнулены.
- Rust retention audit: 19 projected callbacks, 8 обычных no-op, 4 уникальных
  archive refs, 0 recall calls и 0 errors. Recovery моделью в паре не проверена;
  byte counts не переведены в токены. Обычный complete-episode ratio недоступен,
  2× не подтверждено; retention отдельно от replacement tools не изолирован.
- Все пять captured snapshots прошли узкие внешние cumulative checks; usage,
  pins, одинаковые prompts и cleanup независимо проверены. Отчёт сохраняет все
  попытки и ограничения. Новые платные вызовы, повторы и улучшения не разрешены.

Лёгкая проверка ресурсов после terminal: RAM 3,7 GiB всего, 1,7 GiB available;
swap 1,4 из 4,0 GiB занят; на `/` свободно 18 GiB. Чужие процессы и артефакты
не трогать. Исторические ограничения: [checkpoint 9 декабря](continuation_2026-12-09_ru.md).
