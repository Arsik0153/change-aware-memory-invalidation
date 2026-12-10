# Retention experiment завершён

Rust завершил все три шага и прошёл cumulative quality checks. Native остановился на пороге общего token budget во время третьего шага. Этот диагностический запуск не подтвердил 2×.

[HTML с графиком](report.html) · [Receipt](receipt.json) · [Frozen protocol](protocol.json) · [Независимый аудит](../../docs/retention_terminal_audit_2026-12-10.json)

| Метрика | Native | Rust |
|---|---|---|
| Пройденные этапы | 2 из 3; T3 не оценён | 3 из 3 |
| Наблюдаемые токены | ≥764 841; полный итог неизвестен | 549 433 |
| Полный client span episode | недоступен после прерывания | 591.808 s |
| Полный workflow | 674.097 s затрачено | 601.323 s |
| Workflow с сетью setup/cleanup | 674.741 s | 601.937 s |
| Уникальные assistant IDs | 30; 1 aborted без usage | 27; usage complete |

Одинаковые gpt-6.1-sol#high, Requests BASE, три последовательных public prompt без reset. Лимиты на весь episode: 900 s и 750 000 наблюдаемых токенов. На каждый turn: 64 шага. Порядок: Native, затем Rust. Повторных модельных запусков нет.

Первичная длительность охватывает все turn и IPC, pause/export/ACK, archive IO, recall и fallback. Полный native client span отсутствует, поэтому он равен null в receipt. Успешные ранние turn не считаются бесплатными.

Вторичная длительность workflow включает копирование исходников, startup, auth, работу модели и инструментов, capture, grading и cleanup. Network setup/cleanup записаны отдельно. Общая активная длительность двух controller: 1278.307 s. От admission до финальной фиксации времени, включая разрыв классификации: 1343.925 s.

Native достиг порога с известным lower bound 764 841 токен. Последний запрос прерван без полного usage. Turn 3 был отправлен и остался без immutable terminal snapshot. Его качество и дальнейшие затраты неизвестны.

Проверены 91, 182 и 273 cumulative acceptance assertions и по два upstream tests. Native имеет только первые два оценённых snapshot. Rust имеет все три. Grading начат после удаления соответствующего worker container.

Retention audit Rust: 27 context-hook callbacks, из них 19 projected с 19 разными incoming/output hashes, 4 уникальных exchange archive refs и 60 повторных exchange occurrences. Восемь no-op имеют причину no closed previous user turn. code_history calls: 0. Failed-open/errors: 0. Суммарные 605.079 ms callback уже входят в client span.

Это audit событий context hook. Сериализация платных provider requests не записывалась. Byte counts не переведены в токены. Exact recall проверен отдельным zero-model proof, а модель в этой паре recall не вызывала.

Одна authored development pair не изолирует retention от replacement named-context tools. Native episode не завершён, поэтому обычные episode time/token ratios и равнокачественная 2× efficacy claim отсутствуют. Все containers и private state удалены. Новых улучшений или запусков в этом scope не будет.

Protocol SHA-256: `6b80b43c1ebeb2c8e2d5f74fc31922d0811553ca86d10d8ebed29171bf06588a`. Measurement commit: `b7a498ea4d4b896072f4d98b2ab2bfc504acc832`.

Воспроизведение сводки без модельных вызовов: `python3 reports/rust-tools-retention-20261210-v1/make_report.py`. График: `uv run --no-project --with matplotlib==3.10.8 python reports/rust-tools-retention-20261210-v1/plot_report.py`.
