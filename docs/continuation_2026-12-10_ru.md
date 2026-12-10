# Продолжение retention experiment: 10 декабря 2026

Текущий scope пользователя: закончить начатый working-set retention experiment,
вернуть проверенный результат и остановиться. Новую итерацию улучшений не открывать.
Историю и ограничения сервера сохраняет [предыдущий checkpoint](continuation_2026-12-09_ru.md);
для следующего действия использовать этот короткий статус.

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
  Следующий шаг — freeze без модельных вызовов и короткий admission receipt.
- Предлагается одна diagnostic pair в порядке native → Rust: одна session и
  workspace на вариант, три последовательных turn без reset; 900 секунд и
  750 000 наблюдаемых токенов на весь episode, 64 шага на turn. Сохранить все
  попытки, ошибки, затраты и cumulative quality каждого turn; не выбирать только
  успешные строки. Это предложение, не выданный paid GO.
- Платные модельные вызовы пока не разрешены. Дождаться product proof и controller
  wiring, зафиксировать общий runtime и prospective protocol, затем получить
  отдельный GO на эту единственную pair. После terminal result провести
  независимый аудит и вернуть итог; не начинать следующий кандидат.

Лёгкая проверка ресурсов при обновлении: RAM 3,7 GiB всего, 1,9 GiB available;
swap 1,5 из 4,0 GiB занят; на `/` свободно 18 GiB. Повторить проверку перед тяжёлой
фазой; один тяжёлый job за раз. Чужие процессы и артефакты не трогать.
