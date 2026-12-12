# Продолжить разработку CAMI

Следуйте [рабочему манифесту](working_manifest_ru.md). Этот файл хранит точку
входа и ограничения сервера на 9 декабря 2026 года, а не новый результат скорости.

## Выберите правильный checkout

1. Проверьте branch, commit и `git status --short` перед любыми изменениями.
2. Продолжайте продуктовую разработку в `/root/apps/change-aware-memory-invalidation`,
   ветка `main` после интеграции `feature/cami-selective-context` 12 декабря.
   [Итоги за 10–11 декабря](../README.md#rust-tools-for-opencode--11-december-2026)
   дополняют исторические сведения ниже. Исходные product/controller commits
   и заморозки указаны ниже в текущем продолжении Rust/OpenCode.
   Здесь находятся Python/OpenCode интеграция, native context plugin и Rust MCP.
3. Сохраняйте существующий Rust checkout как read-only доказательства:
   `/root/.t3/worktrees/change-aware-memory-invalidation/experiment-cami-post-cl-0745828633aadb5f`.
   При проверке он чистый, HEAD `dc8618d`. Это standalone-эксперименты `rustc`,
   без полноценного OpenCode tools/MCP слоя и native context plugin.
4. Для исторических ограничений прочитайте в Rust checkout
   `experiments/RUST-GATES.md` и соответствующие `PROTOCOL.md` и `RESULT.md`.
   Аудит установил, что модельные Rust-опыты используют `codex exec`.
   Эти результаты не являются сравнением с инструментами OpenCode.
5. Проверяйте продуктовый путь через настоящий OpenCode CLI 2.2.5.
   [Последний полный отчёт Python-версии](../reports/selective-context-20261115/README.md)
   фиксирует отрицательный результат цели 50%, а не готовую Rust-поставку.
6. Не переносите исходники и выводы между ветками без проверки идентичности.
   В рабочей копии хранятся локальные архивы и результаты сборки.
   Коммитите только собственные проверенные файлы.

Remote root checkout при проверке: `origin`,
`https://github.com/Arsik0153/change-aware-memory-invalidation`.
Данные доступа не включайте в журналы и отчёты.

## Проверьте запас ресурсов

Снимок `free -h`, `df -h .`, `uptime`, `nproc` и `du -sh` около 18:35 UTC:

| Ресурс | Наблюдение |
| --- | --- |
| RAM | 3,7 GiB всего, 1,6–1,7 GiB available |
| Swap | 4,0 GiB всего, 1,3 GiB занято |
| CPU | 2 логических CPU, load average 0,72 / 0,37 / 0,28 |
| Диск `/` | 75 GiB всего, 51 GiB занято, 22 GiB свободно |
| Root `output` | 1,6 GiB |
| Root `reports` | 803 MiB |
| Root `.git` | 1,9 GiB |
| Root `.venv` | 265 MiB |
| Root `artifacts` | 244 KiB |
| Все соседние worktrees CAMI | 3,3 GiB |
| Rust checkout `experiment-cami-post-cl-0745828633aadb5f` | 5,4 MiB |
| Worktree `feature-cami-v2-task-me-1fd075d2c5b84aa1` | 1,2 GiB |
| Worktree `experiment-cami-behavio-414963a5cfdd2b30` | 732 MiB |

Эти размеры отражают каталоги в момент чтения, не эксклюзивный физический расход
общего Git-хранилища. Root `target` и вложенные `target` до глубины 4 не найдены.
Самые крупные процессы по RSS без аргументов команд: `codex` около 325–332 MiB,
`node` 229–270 MiB, `t3` 264–269 MiB, `opencode` 160–168 MiB,
`next-server` около 140 MiB. Это общий сервер с другими сервисами.

1. Перед тяжёлой фазой повторите `free -h`, `df -h .` и `uptime`.
2. Смотрите процессы через `ps -eo pid,ppid,comm,rss,%mem,%cpu --sort=-rss`.
   Не выводите полные аргументы, которые могут содержать секреты.
3. Начните с одного build job и одной модельной сессии максимум.
   Для Cargo, если он появится, установите `CARGO_BUILD_JOBS=1`.
   Пока пики RSS неизвестны, выполняйте сборку и сессию последовательно.
4. Разрешайте их пересечение только вне измеряемой серии, после измерения пиков,
   если сумма ожидаемого дополнительного RSS оставляет не менее 768 MiB available.
   Нынешние 1,6–1,7 GiB не доказывают безопасность совместного запуска.
5. При available ниже 768 MiB прекратите допуск новых тяжёлых операций.
   При available ниже 512 MiB или устойчивом swap thrashing остановите только
   собственную тяжёлую задачу штатным способом и сохраните причину прерывания.
6. Проверяйте активный swap через `vmstat 1 5` при падении available.
   Наличие уже занятого swap само по себе не означает активный thrashing.
7. При свободном диске ниже 5 GiB прекратите новые сборки и серии.
   Не ждите ENOSPC. История декабрьских запусков содержит исчерпание диска.

## Ограничьте накопление артефактов

1. До запуска задайте собственный каталог результатов и квоту его роста.
   Начальный предел для новой серии на этом сервере составляет 2 GiB.
2. Сохраняйте исходный протокол, receipts, hashes, все попытки, сбои и полный
   учёт затрат. Не удаляйте обязательные доказательства для улучшения показателей.
3. Держите для активного кандидата текущую сборку и одну проверенную предыдущую.
   Избегайте нескольких полных архивов одного и того же набора.
4. До удаления собственных воспроизводимых build-артефактов проверьте команды
   восстановления и отсутствие единственной копии доказательств.
5. Для старых worktrees, архивов и чужих процессов сначала определите владельца
   и назначение. Эта инструкция не разрешает их удаление или остановку.
6. Выполняйте очистку между измеряемыми сериями и фиксируйте изменение состояния.

## Завершите следующий пакет

1. Завершите через субагента новый Rust MCP пакет `rust/code-tools`
   с `code_find`, `code_read` и `code_apply` в активном root checkout.
   Добавьте интеграционные шаблоны и инструкции для OpenCode.
2. Проверьте через другого субагента реальный MCP транспорт и native OpenCode smoke.
   Наличие бинарника и успешный вызов вне OpenCode не заменяют эту проверку.
   [Независимый review первого пакета](../reports/rust-tools-development-20261209/review-v1.md)
   сохраняет проверенный binary SHA и результаты прямого stdio probe.
3. После проверки подключите `scripts/rust_tools_benchmark` с настоящей native-базой,
   полной стоимостью схем и контекста и сохранением всех попыток.
4. До дорогой серии проверьте usage, независимое качество, изоляцию ответов
   и ресурсную квоту. Дорогие модельные серии выполняйте после готовности пакета.
5. Сохраните отрицательный или положительный результат с границей применимости.
6. Создайте milestone-коммит точного списка проверенных файлов и push рабочей ветки.
7. Запишите новый commit, команды возобновления и следующий пакет.

## Учтите ограничения прежних результатов

- Сравнивайте новые инструменты с native, а не только с медленным CAMI.
  [Малый v2 опыт](../reports/cami-v2-20261115/README.md) сохранил качество,
  но увеличил время на 3,76% и token work на 56,12%.
- Проверяйте полную исходящую историю и стоимость контекстной инъекции.
  В [опыте selective context](../reports/selective-context-20261115/README.md)
  сокращение повторных фрагментов сопровождалось ростом общего объёма сообщений.
  Совпадение общего качества также скрывало ухудшение на отдельном репозитории.
- Сохраняйте результат и usage до операционного допуска.
  Тот же отчёт фиксирует несовпадения hook-аудита с assistant requests.
  Успешная отдельная проверка не исправляет неполноту старой попытки.
- Разделяйте local tool и полную задачу.
  [Прежний MCP microbenchmark](../reports/opencode-source-prefix-mcp-confirmation-20261106/README.md)
  ускорил отдельный changed-snapshot lookup, но не полный workflow.
- Не обещайте удвоения всего агента от замены языка.
  [Ноябрьское продолжение](../reports/session-20261114/README.md) отмечает малую
  долю наблюдаемых backend-операций и неполноту этого профиля.

## Текущее продолжение Rust/OpenCode


Цель активна; платные запуски остановлены. Добавлен общий chronological episode
mode: host передаёт только текущий prompt, затем снимает immutable source/answer/
usage под подтверждённой паузой собственного контейнера; будущие prompts/graders
не монтируются. Одна session и живой workspace продолжаются без reset. После
удаления worker каждый snapshot направляется в cumulative canonical stage grader.
[Контракт runner](../scripts/rust_tools_benchmark/README.md#chronological-episode-mode).
36 focused contracts и Ruff проходят. Единственный zero-model proof
`runs/rust-tools-episode-proof-20261209-v1/receipt.json` прошёл: два turns, разные
user/assistant/idle fences, два независимых snapshots и неподвижный background
writer при pause; synthetic usage 40 = 20 + 20, реальные модели/credentials — 0.
Proof предшествует уточнениям finalization/receipt accounting,
которые проверены локальными contracts; submitted без snapshot не считается unrun. Это не natural corpus и не результат
скорости. Независимый critical-path source review — NO BLOCKER; accounting finding закрыт.
Реальный authored episode и BASE/reference cumulative sanity готовятся
отдельно; paid GO пока нет. V7 STOP и восемь unrun controls остаются без изменений.

[V7 diagnostic](../reports/rust-tools-development-20261209/diagnostic-real-v7.md)
остановлен на **8/16**: все real quality/source/usage проверки пройдены, восемь
controls не запускались. Не heldout, не независимая приёмка, n=1; цель 2× не достигнута.
Primary был объявлен до seal: client-observed task latency по существующему
`phases.agent_interval_seconds` с HTTP/polling/capture и total observed tokens.
Full workflow остаётся обязательным secondary; старые scopes не переобозначены.
Real-only описательные медианы Rust/native: client 0,871425, tokens 0,906656,
full 0,905395; это не оценка всей незавершённой 16-матрицы.

Global spend, не estimator: Rust client 180,476166 с / full 203,279788 с /
191 705 токенов / 23 requests; native 171,785922 с / 194,427710 с /
191 408 токенов / 24 requests. Proxy-регрессия, missing test-file discovery и
необязательный отсутствующий Black сохранены; environment не менялся.
Published source может email-маскироваться после execution: не заявлять все bodies
byte-exact или exercised range-dedup без evidence. Bytes не заменяют tokens.

Product `e2988dff5b23d58536b0736e760c6c7ac2f62128`, harness `a5ca6e6`,
docs `ac4396fff4d6401f3e497bdf9f5ad6fd6446ac96`, Rust 0.7.0 SHA-256
`d13d229b0e7875f1254ba2834772436b4bbeea2caba5e3c11ea0869b9dc48d54`.
Backup: `runs/rust-tools-real-20261209-protocol-v4/runtime/cami-code-tools-v7`.
Один full16 protocol SHA `51c6ffb3fa5bcbd9aa02bef1957a453e58339281b5ec817cdbd6526ff255515b`,
execution `runs/rust-tools-real-20261209-pilot-v4`, `STOPPED.json` блокирует продолжение.
Все три images имели proof; deferred не было. Graph interpretation и оговорка
«53 checks до последнего простого hard-cap guard, после него release build»
сохранены до seal. Независимые аудиты всех пар расхождений не нашли.
Новых paid runs до нового пакета/протокола нет. Цель остаётся активной; следующий
lifecycle пакет пока только проектируется, warm execution не реализован.

Premise screening, не physical bound: 23/24 requests и normalized prompt totals
185 851/186 073 почти не сократились; сумма Rust MCP tool-state intervals около
0,280 с. Reviewer обнаружил 98 B exact structured-source overlap; это не весь
semantic/context replay и не raw provider attribution. При прежних rounds/base
prefix renderer-only compaction не подтверждает 2×, что мотивирует другой
архитектурный уровень lifecycle/context. Более короткие prompts могут влиять на
provider latency; нулевой эффект не утверждается. Условный 119k counterfactual
не используется как estimator или доказанная нижняя граница.

### Предыдущий v6 diagnostic

[V6 real diagnostic](../reports/rust-tools-development-20261209/diagnostic-real-v6.md)
остановлен после **8/16** исходных попыток: четыре real dev cases завершены,
восемь tiny controls не запускались. Все quality/source/usage проверки пройдены;
это раскрытая разработка, не heldout и не успешная независимая приёмка. Полное
время Rust/native по cases: 1,107675 / 1,012231 / 1,096200 / 0,881520;
наблюдаемые токены: 1,048860 / 1,204809 / 0,896174 / 0,704592. 2× не достигнуто.
Суммарные затраты Rust: 220,554839 с full / 196,216807 с agent interval /
208 896 токенов / 26 requests; native: 211,530857 с / 188,776210 с /
214 591 токен / 26 requests. Вложенные интервалы не суммировать повторно.
Два red regression checks и ошибки discovery сохранены; bytes не являются tokens.

Product `9b28db99b17e326299b64bacbf617a5effc5d4dc`, harness `e300b8a`,
Rust 0.6.0/context SHA `b595776be91508f2a21f471f7f1dc9ce6331e1065f197a3483460272afb8dea6`.
Сборка сохранена под `runs/rust-tools-real-20261209-protocol-v3/runtime/cami-code-tools-v6`.
Parent protocol SHA `2a5b6b721fcff7b1bbda5da9aef1c9e99802598a52012e15a8f0ebe5ea21695f`,
supplement SHA `d7473af1166b0aca4415fa7abde1b4653796fd21257269a76f96d38aec70843f`.
Execution: `runs/rust-tools-real-20261209-pilot-v3` и
`runs/rust-tools-real-20261209-requests-pilot-v6`; оба имеют `STOPPED.json`.
Supplement сохраняет первые четыре Click outcomes и исходный порядок без reruns.
Независимые read-only аудиты расхождений не нашли. Receipt хранит оба seal/STOP,
raw hashes и setup errors; новых архивов source нет.

Цель активна. V7 bundle/compact renderer утверждён, engineer начал реализацию
после окончания timing. Больше v6 не запускать после смены продукта; новые модели
требуют отдельного допуска и нового preregistered protocol. Следующий дизайн
сохраняет dev corpus и отдельно рассматривает persistent nav→edit; главный clock
выбрать заранее, без пересчёта исторических результатов.

### Предыдущая v5 остановка и v6 подготовка

[V5 diagnostic](../reports/rust-tools-development-20261209/diagnostic-real-v5-first-pair.md)
остановлен после **2 из 16** попыток: первая Click navigation pair завершена,
остальные 14 не запускались. Оба варианта прошли 17 acceptance checks и 2 canonical
tests, source guard и полный usage, без ошибок. Rust — 29,083191 с / 32 741 токен /
5 assistant requests; native — 29,552568 с / 25 491 / 5. Rust/native: время
0,984117 / токены 1,284414. Отрицательный token diagnostic, один запуск на вариант;
цель 2× не достигнута, различие времени не считать доказанным ускорением.
Candidate использовал code_read и code_find с явным `view="lines"`; syntax-aware
definition expansion в этой live паре не использовался.

Продукт/controller `937e1108167d1cf252993bb07f47754c78634b38`, Rust 0.5.0 SHA-256
`bdc2c681c5dbe5ddec4df6fbcd9bba603ec5d6011f04411ba118f3140a6d6315`.
Boundary fix `0b7881b`, readiness fence `017f438` входят в этот общий runtime.
Полный протокол сохранён в
[protocol-real-v5-v2.json](../reports/rust-tools-development-20261209/protocol-real-v5-v2.json),
raw `runs/rust-tools-real-20261209-protocol-v2/protocol.json`, SHA-256
`13b597def78bcafb12b3b1d41f51887e615a3f958580cedf02b31cb2970c752d`.
Execution: `runs/rust-tools-real-20261209-pilot-v2`; `STOPPED.json` блокирует
возобновление. Точная v5-сборка сохранена и проверена в
`runs/rust-tools-real-20261209-protocol-v2/runtime/cami-code-tools-v5`.
[Hash manifest](../reports/rust-tools-development-20261209/diagnostic-real-v5-hashes.json)
и короткий receipt сохраняют обе попытки и все их затраты: 58,635758 с /
58 232 наблюдаемых токена / 10 assistant requests. Независимый read-only аудит пары
завершён: расхождений не выявлено, отдельный большой отчёт не создавался.

Цель остаётся активной; live v5 остановлен на 2/16. Реализация v6 `code_context`
готова: 41 focused check и source review без блокеров; release 0.6.0 SHA-256
`b595776be91508f2a21f471f7f1dc9ce6331e1065f197a3483460272afb8dea6`.
[Один Click exposure proof и публичный RPC](../reports/rust-tools-development-20261209/context-profile-v6-readiness.json)
прошли без provider calls: основной профиль показывает context/read/apply без
find/view, `names=["click.echo"]` разрешается к неизменённому исходнику utils.py.
Новый основной
profile подключается явно через `--profile context`; compatibility сохраняет
прежний `code_find`. Baseline, public tasks, grade и лимиты не меняются.
PM разрешил только первую Click navigation integration pair после стабильных
commits/freeze/resource admission; полный прежний план 4+4 сохраняется, но прочие
images остаются deferred и не допускаются к paid run без своего inventory proof.
Остальные 14 v5 попыток не продолжать.

Открытый дизайн следующего протокола: заранее разделить пользовательскую задержку
OpenCode (prompt accepted → final answer при одинаковой готовности) и полный
экспериментальный workflow с containers/auth/canonical grade/artifacts; главный
критерий выбрать до измерений. Текущие full результаты и выводы не пересчитывать:
2× сейчас нет и по agent interval. Отдельно рассмотреть обычную persistent session
nav→edit как самостоятельный stratum, сохранив инициализацию, все предыдущие шаги
и токены. Это пока дизайн, без изменения текущего run или вычитания затрат.

### Предыдущий real diagnostic v4

[Реальный dev diagnostic v4](../reports/rust-tools-development-20261209/benchmark-real-partial-v1.md)
остановлен: **6 из 16** попыток завершены, десять не запускались. Все шесть
прошли узкие внешние проверки и usage. Rust/native по трём завершённым парам:
Click navigation — время 1,137142 / токены 1,196714; Click context cleanup —
0,786102 / 0,747617; Requests proxy isolation — 0,875369 / 1,070972.
Это раскрытые development cases, по одному запуску на вариант, без вывода 2×.
Последняя Requests navigation и восемь tiny controls остаются незапущенными;
полную матрицу и заранее объявленное взвешивание не считать завершёнными.

Продукт измерения `78d88af`, controller `48f52f4`, Rust 0.4.0 SHA-256
`8841d43361a6ee4638992e4c554f0cd3c228f38450afc0100b801b2d99e5833f`.
Frozen protocol: `runs/rust-tools-real-20261209-protocol-v1/protocol.json`, SHA-256
`34faa8f0c503ee57fd1b5f6a5659fb16c2a6724855204080befe00bdc48c9919`.
Execution: `runs/rust-tools-real-20261209-pilot-v1`; `STOPPED.json` запрещает
возобновление. Сохранённая сборка v4 находится под `runtime` frozen protocol.
Лимиты реальных задач были одинаковыми: 300 секунд / 150 000 наблюдаемых токенов /
64 шага. Ни одна завершённая попытка не исчерпала лимит.

Requests выявил общий runtime confound: provider proxy-переменные проникали в
shell tests. В обеих попытках одна broad pytest-команда завершилась exit 1,
затем повтор с очищенным окружением прошёл. Canonical grade — 9 acceptance / 4
protected tests — прошёл в обеих. Все ошибки, токены и задержки остаются в старых
данных; причины отдельных provider/model задержек неизвестны, ничего не вычитать.
Шесть real workflows суммарно стоили 414 744 наблюдаемых токена и 42 assistant
requests; это не весь расход проекта и не billing.

Для новых протоколов реализовано отделение provider transport от task environment через
поддерживаемый `api.shell.hook('create.before')`: восстанавливаются восемь proxy
ключей из task overlay до transport injection, включая defaults immutable image.
Явные назначения внутри команды сохраняются, provider process и confinement не
меняются; audit не содержит proxy values. [Локальное доказательство](../reports/rust-tools-development-20261209/task-environment-boundary-v1.json)
без моделей проверило defaults, project overlay, explicit assignments и конкретные
затронутые upstream Requests проверки: 227 passed / 13 skipped и 82 passed /
12 skipped / 451 deselected. Это воспроизведение runtime-сбоя, а не сертификат
всего Requests. Первый сбой настройки самого proof также сохранён.
Boundary прошёл независимый review; syntax-aware v5 и новый freeze описаны выше.

Новый общий runtime заменяет только безусловную startup-паузу 1 секунда
поддерживаемой проверкой `/api/plugin`: required plugins должны быть active,
а исключённые read/grep/glob отсутствовать у replacement; MCP connected проверяется
отдельно. Deadline 30 секунд, polling/elapsed/states сохраняются. [Zero-model lifecycle proof](../reports/rust-tools-development-20261209/startup-readiness-v1.json)
прошёл для обоих профилей с немедленным выполнением shell после fence.
Это не вывод о выигрыше времени; старые секунды не вычитать, completion polling
250 мс остаётся прежним.

### Предыдущие tiny controls

[Опыт v3](../reports/rust-tools-development-20261209/benchmark-pilot-v3.md)
завершён: восемь из восьми workflow прошли узкие внешние проверки и учёт usage.
Медиана Rust/native: время 1,03490685; все наблюдаемые токены 0,93359520.
Цель 2× не подтверждена; это четыре раскрытых tiny controls, один повтор.
Продукт измерения `54f91ef`, controller `3c5378d`, binary SHA256
`71d87afe7efc66b5fd94ddba425b897d74fcf69b31c04f4973c2022430006655`.
Frozen protocol: `runs/rust-tools-dev-20261209-protocol-v3/protocol.json`, SHA256
`9c2bae5601801abac4551e2d1943efc71a9dc6d849b2a854fbdbf62289d1a7b2`.
Execution: `runs/rust-tools-dev-20261209-pilot-v3`;
[компактный архив](../reports/rust-tools-development-20261209/benchmark-pilot-v3-evidence.tar.gz)
сохраняет final sources и frozen controller.

[Опыт v2](../reports/rust-tools-development-20261209/benchmark-pilot-v2.md)
остаётся остановленным после шести из восьми попыток; не возобновлять.
PYTHONSAFEPATH для native child исправлен, shell exit учитывается отдельно.
Replacement прошёл
[фактическую проверку сериализованных инструментов](../reports/rust-tools-development-20261209/inventory-v3.json).
Четыре controls сохраняются в следующем плане без выбора только выигравших строк.
[Отбор Click и Requests](../reports/rust-tools-development-20261209/real-repository-selection-v1.md)
проведён до результатов реальных dev cases. Будущая независимая heldout-приёмка
отдельна от раскрытых development-задач; 2× пока не доказано.
