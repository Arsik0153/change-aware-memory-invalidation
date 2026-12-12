"""Static Russian view. Only accepts the allowlisted projection."""
from html import escape

LABELS = {
    "launch_seconds": "Запуск целиком, с", "client_seconds": "Клиент, с",
    "tool_union_seconds": "Инструменты без пересечений, с", "observed_tokens": "Токены сессии",
    "repeated_tool_fields_tokens_proxy": "Прокси · поля инструментов с повторами",
    "assistant_requests": "Раунды ассистента", "charged_seconds": "С подготовкой, с",
    "charged_observed_tokens": "Токены с подготовкой", "input": "Вход", "output": "Выход",
    "reasoning": "Рассуждение", "cache_read": "Чтение кеша", "cache_write": "Запись кеша",
    "tool_definitions": "Прокси · схемы и описания", "function_calls": "Прокси · вызовы",
    "function_outputs": "Прокси · ответы инструментов", "instructions": "Прокси · инструкции",
    "remaining_input": "Прокси · остальной вход", "raw_body_tokens_proxy": "Прокси · весь запрос",
    "strict_tool_provider_tokens": "Фактические токены инструментов",
}
STATUS = {
    "started": "Запущено", "complete": "Завершено", "grade_valid": "Оценка достоверна",
    "quality": "Проверки пройдены", "operational": "Штатная работа", "wire_valid": "Запросы проверены",
    "usage_complete": "Учёт полный", "container_cleanup_proven": "Контейнер удалён",
    "state_removed": "Состояние удалено", "regression_nodes_match": "Набор тестов совпал",
    "invalid_evidence": "Повреждены данные", "counts_valid": "Разбивка запросов проверена",
    "failed_commands": "Ошибки команд", "failed_tool_calls": "Ошибки инструментов",
    "acceptance_checks_executed": "Приёмочных проверок", "hook_invocations": "Срабатываний до отправки",
    "known_observed_tokens": "Известно токенов", "other_tools": "Видов вне списка",
    "first_seen_transmitted_function_calls": "Вызовов впервые в запросе",
}
TIMES = {
    "preflight_seconds": "Предварительный запуск", "source_copy_and_git_seconds": "Копирование и Git",
    "container_launch_seconds": "Запуск контейнера", "startup_seconds": "Старт клиента",
    "offline_grading_seconds": "Внешняя оценка", "server_cleanup_seconds": "Остановка сервера",
    "container_cleanup_seconds": "Удаление контейнера",
}
HEAD = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>OpenCode · две задачи</title>
<style>
body{max-width:1080px;margin:auto;padding:3vw;color:#192f43;background:#f6f7fa;font:16px/1.5 system-ui}
h1,h2,h3{line-height:1.2;margin:1.6em 0 .6em}h1{margin-top:.4em}p{max-width:85ch}
section{overflow:auto;background:white;border-radius:10px;margin:12px 0}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:7px 12px;text-align:right;border-bottom:1px solid #dfe6ed;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{background:#e5edf5}
.native{color:#1454a4}.rust{color:#a53611}b{font-weight:650}
article{background:white;padding:12px 18px;margin:10px 0;border-radius:10px;break-inside:avoid}
.bar{display:grid;grid-template-columns:6em 1fr 7em;gap:8px;align-items:center;text-align:right}
i{background:currentColor;height:12px;border-radius:2px;print-color-adjust:exact}
aside{background:#fff0d6;padding:14px;border-left:4px solid #b66b08}
</style><body><h1>OpenCode · две задачи</h1>
<aside>Диагностический пилот. Изменения кода требуют независимого просмотра.
Ускорение и экономия в 2 раза не доказаны. «?» означает, что данных нет или они неизвестны.</aside>
<p>Запуск включает проверку окружения, работу клиента, внешнюю оценку и очистку.
Клиент — интервал агента. Время инструментов — объединение интервалов.
Эти величины вложены, складывать их нельзя.</p>
<p>Токены сессии — наблюдаемый нормализованный расход с учётом кеша.
Прокси o200k_base считает поля до отправки, включая повторную историю и схемы.
Доставка, скрытые повторы, счёт провайдера и фактические токены инструментов неизвестны.</p>"""


def fmt(x):
    if x is None:
        return "?"
    if type(x) is bool:
        return "да" if x else "нет"
    if type(x) is float:
        return f"{x:.6g}".replace(".", ",")
    return escape(str(x))


def table(headers, rows):
    def line(tag, cells):
        return "<tr>" + "".join(f"<{tag}>{fmt(x)}</{tag}>" for x in cells) + "</tr>"
    return "<section><table>" + line("th", headers) + "".join(line("td", r) for r in rows) + "</table></section>"


def render(data):
    rows, stats = data["rows"], data["comparisons"]
    names = [f'{r["task"]} · {r["arm"]}' for r in rows]
    out = [HEAD]
    if stats:
        out.append('<h2>По задачам</h2><p><b class="native">Синий · native</b> и '
                   '<b class="rust">терракотовый · Rust</b>. Общая шкала у четырёх полос одного показателя.</p>')
        if not all(r["quality"] for r in rows):
            out.append("<aside>Есть провал внешней проверки. Затраты показаны для всех попыток. Качество неравноценно либо не подтверждено.</aside>")
        for k in list(LABELS)[:7] + ["tool_definitions", "function_calls", "function_outputs"]:
            peak = max((r[k] or 0 for r in rows))
            if peak == 0:
                continue
            out.append(f"<article><b>{LABELS[k]}</b>")
            for i in (1, 0, 2, 3):
                x = rows[i][k]
                width = "" if x is None else f'<i style="width:{100*x/peak:.6g}%"></i>'
                out.append(f'<div class="bar {rows[i]["arm"]}"><b>{names[i]}</b><span style="display:grid">{width}</span>{fmt(x)}</div>')
            out.append("</article>")
        out.append("<h2>Отношения и абсолютные суммы</h2><p>Rust / native по задаче. Меньше 1 — меньше расход. "
                   "Медиана двух отношений с равным весом. При нулевой базе отношение неизвестно.</p>")
        out.append(table(["Показатель", "№ 1", "№ 2", "Медиана", "Σ native", "Σ Rust"],
                         ([LABELS[k], *s["rust_over_native"], s["median"], s["sums"]["native"], s["sums"]["rust"]]
                          for k, s in stats.items())))
    else:
        out.append("<aside>Серия неполна или данные не прошли сверку. Только наблюдения, без сравнений.</aside>")
    for title, fields in (("Ход и качество", STATUS), ("Исходные значения", LABELS), ("Этапы, с", TIMES)):
        out.append(f"<h2>{title}</h2>" + table(["Показатель", *names], ([v, *(r[k] for r in rows)] for k, v in fields.items())))
    out.append("<h3>Регрессионные тесты</h3>" + table(["Состояние", *names],
               ([k, *(r["regression"][k] for r in rows)] for k in rows[0]["regression"])))
    out.append("<h2>Инструменты</h2><p>Число вызовов / объединённое время, с. Времена разных инструментов "
               "могут пересекаться. В shell и execute возможны тесты и обходные действия. Их назначение неизвестно. "
               "Прочерк — нет записи в полном списке.</p>")
    tools = dict.fromkeys(["shell", "execute", *(k for r in rows for k in r["tools"])])
    def tool(r, k):
        if k not in r["tools"]:
            return "—" if r["complete"] else "?"
        return " / ".join(map(fmt, r["tools"][k]))
    out.append(table(["Инструмент", *names], ([k, *(tool(r, k) for r in rows)] for k in tools)))
    out.append("<h2>Прокси по отправкам</h2><p>Категории токенизированы отдельно. Не складывать между собой "
               "или с расходом сессии. «Поля» включают схемы, вызовы и ответы.</p>")
    out.append(table(["Попытка", "№", "Поля", "Схемы", "Вызовы", "Ответы", "Инструкции", "Прочее", "Запрос"],
                     ([name, i, *(s[k] for k in ("repeated_tool_fields_tokens_proxy", "tool_definitions",
                       "function_calls", "function_outputs", "instructions", "remaining_input", "raw_body_tokens_proxy"))]
                      for name, r in zip(names, rows) for i, s in enumerate(r["sends"] or [], 1))) if any(r["sends"] for r in rows) else "<p>Разбивка неизвестна.</p>")
    out.append(f'<h2>Учёт серии</h2><p>Замечаний в отчёте — {fmt(data["issues"])}. Подготовка Rust '
               f'входит в freeze ({fmt(data["rust_setup_seconds_in_freeze"])} с). Общие расходы делятся на четыре '
               'попытки, расходы варианта — на две. Неизвестные затраты исключают полный итог.</p>')
    out.append(table(["Этап", "Секунды", "Начат", "Остановлен", "Печать", "Проверен", "Замечания"],
                     ([k, *(p[x] for x in ("seconds", "started", "stopped", "sealed", "verified", "issues"))]
                      for k, p in data["phases"].items())))
    out.append("<h3>Предшествующие затраты</h3>")
    costs = data["prior_costs"]
    out.append(table(["Статья", "Область", "Секунды", "Токены"],
                     ([c["phase"], c["scope"], c["seconds"], c["observed_tokens"]] for c in costs))
               if costs else "<p>Предшествующие затраты неизвестны.</p>")
    return "\n".join(out) + "</body></html>"
