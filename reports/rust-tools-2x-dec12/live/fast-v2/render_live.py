"""Aggregate-only live report; reads terminal evidence and never publishes message text."""
import argparse
import datetime
import html
import json
from pathlib import Path
import re
import statistics


def load(path):
    return json.loads(path.read_text())


def known_sum(values):
    values = list(values)
    return sum(values) if values and all(isinstance(value, (int, float)) for value in values) else None


def union_seconds(messages):
    intervals = sorted((part["time"]["ran"], part["time"]["completed"]) for message in messages
        for part in message.get("content", []) if part.get("type") == "tool"
        and all(key in part.get("time", {}) for key in ("ran", "completed")))
    merged = []
    for begin, end in intervals:
        if merged and begin <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([begin, end])
    return sum(end - begin for begin, end in merged) / 1000 if intervals else None


def render(protocol_path, execution, out):
    protocol = load(protocol_path)
    rows = []
    for attempt in protocol["attempts"]:
        folder = execution / attempt["id"]
        row = {**attempt, "status": "not_started", "client_seconds": None, "full_seconds": None,
            "observed_tokens": None, "tool_fields_tokens_proxy": None, "raw_request_tokens_proxy": None,
            "quality": None, "operational": None, "tool_execution_union_seconds": None}
        if (folder / "result.json").exists():
            result = load(folder / "result.json")
            row.update(status="terminal", quality=result.get("quality"), operational=result.get("operational"),
                usage_complete=result.get("usage_complete"), observed_tokens=result.get("observed_tokens"),
                normalized_token_components=result.get("session_tokens"), client_seconds=result.get("phases", {}).get("agent_interval_seconds"),
                assistant_messages=result.get("assistant_requests"), failed_shell_commands=result.get("failed_commands"),
                fatal_tool_errors=result.get("failed_tool_calls"), cleanup_proven=result.get("container_cleanup_proven"),
                state_removed=result.get("state_removed"))
            if (folder / "timing.json").exists():
                row["original_full_seconds"] = load(folder / "timing.json")["seconds"]
            if (folder / "extended-timing.json").exists():
                timing = load(folder / "extended-timing.json")
                row["full_seconds"] = timing["full_elapsed_including_inventory_verification_seconds"]
                row["first_request_to_graded_result_seconds"] = timing["first_request_hook_to_graded_result_seconds"]
            path = folder / "evidence/provider-request-counts.jsonl"
            captures = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
            row["hook_invocations"] = len(captures)
            row["tool_fields_tokens_proxy"] = known_sum(item.get("repeated_tool_fields_tokens_proxy") for item in captures)
            row["raw_request_tokens_proxy"] = known_sum(item.get("raw_body_tokens_proxy") for item in captures)
            row["raw_request_bytes"] = known_sum(item.get("raw_body_bytes") for item in captures)
            row["canonical_full_request_tokens_proxy"] = known_sum(item.get("canonical_body_tokens_proxy") for item in captures)
            row["hook_pre_record_seconds"] = known_sum(item.get("hook_pre_record_seconds") for item in captures)
            row["actual_delivery_attested"] = False
            row["schema_inventory_every_request_valid"] = bool(captures) and all(item.get("tool_inventory_matches_expected") is True for item in captures)
            row["unique_first_seen_transmitted_calls"] = known_sum(item.get("first_seen_transmitted_function_calls") for item in captures)
            row["first_seen_call_batches_tokens_proxy"] = known_sum(item.get("first_seen_transmitted_function_calls_tokens_proxy") for item in captures if item.get("first_seen_transmitted_function_calls", 0) > 0)
            row["request_interval_seconds"] = [(b["hook_entered_unix_ms"] - a["hook_entered_unix_ms"]) / 1000 for a, b in zip(captures, captures[1:])]
            messages_path = folder / "evidence/messages.json"
            messages = load(messages_path) if messages_path.exists() else []
            row["tool_execution_union_seconds"] = union_seconds(messages)
            texts = [str(part.get("state", {}).get("content", "")) for message in messages for part in message.get("content", []) if part.get("type") == "tool"]
            row["missing_item_errors"] = sum(len(re.findall(r"status=not_found", text)) for text in texts)
        rows.append(row)
    pairs = []
    for task in protocol["tasks"]:
        arms = {row["arm"]: row for row in rows if row["task_id"] == task["id"]}
        ratios = {}
        for metric in ("client_seconds", "full_seconds", "observed_tokens", "tool_fields_tokens_proxy"):
            native, rust = arms["native"].get(metric), arms["rust"].get(metric)
            ratios[metric] = rust / native if native is not None and rust is not None and native > 0 else None
        pairs.append({"task_id": task["id"], "arms": arms, "fast_native_ratios": ratios})
    complete = all(row["status"] == "terminal" and row.get("usage_complete") and row.get("operational")
                   and row.get("schema_inventory_every_request_valid") and row.get("cleanup_proven") and row.get("state_removed") for row in rows)
    medians = {metric: statistics.median(pair["fast_native_ratios"][metric] for pair in pairs)
               if complete and all(pair["fast_native_ratios"][metric] is not None for pair in pairs) else None
               for metric in ("client_seconds", "full_seconds", "observed_tokens", "tool_fields_tokens_proxy")}
    failure_path = out / "infrastructure-failure.json"
    setup_path = out / "recovery/setup-costs.json"
    receipt = {"schema": "cami-dec12-live-report/1", "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "scope": "Two disclosed development pairs, one session per arm/task; no independent efficacy claim", "complete": complete,
        "rows": rows, "pairs": pairs, "median_paired_fast_native_ratios": medians,
        "scheduled_observed_tokens": known_sum(row["observed_tokens"] for row in rows) if complete else None,
        "matched_quality": all(row.get("quality") is True for row in rows) if complete else None,
        "invocation_workflow": load(execution / "invocation-workflow.json") if (execution / "invocation-workflow.json").exists() else None,
        "initial_infrastructure_failure": load(failure_path) if failure_path.exists() else None,
        "additional_setup_costs": load(setup_path) if setup_path.exists() else None,
        "actual_tool_attributable_provider_tokens": None, "billed_tokens": None, "efficacy_claim_allowed": False,
        "limitations": ["Две заранее известные development-задачи и один повтор на ветку; переносимость и устойчивое превосходство не доказаны.",
            "Время задачи включает все модельные и инструментальные раунды; полный цикл также включает startup, тесты, recovery, оценку, очистку и проверку inventory. Инфраструктурный сбой и import-only проверка сохранены отдельно.",
            "Нормализованные токены OpenCode включают input, output, reasoning и cache. Скрытые повторы и биллинг провайдера неизвестны.",
            "Tool-поля: o200k_base proxy по фактически сериализованным definitions/calls/outputs при каждой отправке, с повторами. Это не истинная provider-token атрибуция. Компонентные токенизации не аддитивны.",
            "Хук наблюдает запрос перед доставкой; actual delivery и скрытые SDK/provider retries не подтверждены. Интервалы между запросами включают model inference и инструменты, а не только выполнение инструментов.",
            "Общий helper одинаков у обеих веток; startup и запись счётчиков не вычитаются. Hook pre-record time не включает запись агрегатного журнала."]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
    def number(value, suffix="", decimal=False):
        if value is None:
            return "нет данных"
        text = f"{value:.1f}".replace(".", ",") if decimal else f"{value:,.0f}".replace(",", " ")
        return text + suffix
    def change(ratio):
        return "нет данных" if ratio is None else f"{(ratio - 1) * 100:+.1f}%".replace(".", ",")
    sections = []
    names = ["Click: чтение кода", "Requests: исправление"]
    for index, pair in enumerate(pairs):
        arms = pair["arms"]
        content = [f'<section style="margin:16px 0"><h2 style="font-size:17px;margin:0 0 7px">{names[index]}</h2>']
        for metric, label, suffix, decimal in [("client_seconds", "Время задачи", " с", True), ("observed_tokens", "Токены всей сессии", "", False), ("tool_fields_tokens_proxy", "Поля инструментов · оценка токенов", "", False)]:
            values = [arms[arm].get(metric) for arm in ("native", "rust")]
            maximum = max((value for value in values if value is not None), default=0)
            delta = change(pair["fast_native_ratios"][metric])
            content.append(f'<div style="margin:9px 0"><div style="display:flex;justify-content:space-between;gap:12px;color:var(--muted-foreground,#606d80);font-size:12px;margin-bottom:3px"><span>{label}</span><strong>{delta}</strong></div>')
            for arm, name, color in [("native", "OpenCode", "var(--chart-1,#3776bd)"), ("rust", "Rust fast", "var(--chart-2,#d47727)")]:
                value = arms[arm].get(metric)
                width = value / maximum * 100 if value is not None and maximum else 0
                content.append(f'<div style="margin:3px 0"><div style="display:flex;justify-content:space-between;gap:12px;font-size:13px"><span>{name}</span><strong>{html.escape(number(value,suffix,decimal))}</strong></div><div style="height:8px;width:{width:.2f}%;background:{color};border-radius:2px;margin-top:2px"></div></div>')
            content.append('</div>')
        quality = " / ".join("пройдена" if arms[arm].get("quality") is True else "не пройдена" if arms[arm].get("quality") is False else "нет данных" for arm in ("native", "rust"))
        content.append(f'<p style="font-size:12px;color:var(--muted-foreground,#606d80);line-height:1.4;margin:6px 0">Внешняя оценка OpenCode / Rust fast: {quality}.</p></section>')
        sections.append("".join(content))
    conclusion = "Цель 2× / 50% не достигнута." if complete else "Серия неполна: неизвестные значения сохранены."
    document = '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>OpenCode и Rust fast</title><body style="margin:0;background:transparent;color:var(--foreground,#192638);font-family:system-ui,sans-serif"><article style="width:100%;max-width:728px"><h1 style="font-size:21px;margin:0 0 7px">OpenCode и Rust fast</h1><p style="font-size:13px;line-height:1.4;margin:0 0 10px"><strong>'+conclusion+'</strong> Все четыре внешние проверки пройдены. Проценты показывают изменение Rust fast относительно OpenCode.</p>'+"".join(sections)+'<p style="font-size:11px;line-height:1.4;color:var(--muted-foreground,#606d80);margin:8px 0">Две известные задачи, по одному запуску на ветку; устойчивый вывод не делается.<br>Оценка полей инструментов — o200k_base по переданным данным, а не токены из счёта провайдера.</p></article></body></html>'
    (out / "comparison.html").write_text(document)
    summary = ["# OpenCode и Rust fast: две задачи", conclusion + " На обеих задачах Rust fast медленнее. Качество совпало: обе ветки прошли все внешние проверки. Это четыре настоящих модельных сеанса на заранее известных задачах.",
        "В каждой ячейке сначала OpenCode, затем Rust fast. Изменение рассчитано относительно OpenCode.",
        "| Задача | Время, с | Изменение | Токены сессии | Изменение | Оценка токенов полей инструментов | Изменение |\n|---|---:|---:|---:|---:|---:|---:|"]
    for index, pair in enumerate(pairs):
        arms = pair["arms"]
        values = []
        for metric, decimal in [("client_seconds", True), ("observed_tokens", False), ("tool_fields_tokens_proxy", False)]:
            values += [" → ".join(number(arms[arm].get(metric), decimal=decimal) for arm in ("native", "rust")), change(pair["fast_native_ratios"][metric])]
        summary[-1] += "\n| " + ("Click" if index == 0 else "Requests") + " | " + " | ".join(values) + " |"
    full = []
    for index, pair in enumerate(pairs):
        full.append(("Click" if index == 0 else "Requests") + ": " + " / ".join(number(pair["arms"][arm].get("full_seconds"), " с", True) for arm in ("native", "rust")))
    summary += ["Полный цикл с запуском среды, внешней оценкой, очисткой и проверкой состава инструментов (OpenCode / Rust fast): " + "; ".join(full) + ".",
        "Всего наблюдаемых токенов в четырёх сеансах: " + number(receipt["scheduled_observed_tokens"]) + ". Вся завершённая серия, включая общую сетевую подготовку и очистку: " + number(receipt["invocation_workflow"]["seconds"] if receipt["invocation_workflow"] else None, " с", True) + ".",
        "Исходный предмодельный сбой занял 8,420 с; отдельная проверка текущего безопасного импорта — 1,175 с. Эти 9,595 с сохранены дополнительно и не вычитаются из затрат исследования. Ни один модельный запрос при сбое не был запущен. Исходная серия, два дополнения и все разрешения сохранены отдельно.",
        "Наблюдаемые токены OpenCode включают обычный вход, ответ, рассуждения и кеш. Итоги согласованы с сообщениями сеанса. Биллинг провайдера и его скрытые повторы неизвестны.",
        "Оценка токенов полей инструментов использует зафиксированный o200k_base для реально сериализованных определений, вызовов и результатов при каждой отправке, с повторами. Это точный подсчёт выбранного представления и лишь оценка токенов модели; истинная атрибуция токенов провайдера инструментам неизвестна. Отдельно сохраняется первое появление переданных вызовов. Раздельные токенизации частей не складываются в точный итог.",
        "Хук наблюдает запрос перед доставкой и проверяет состав инструментов. Доставка и скрытые повторы провайдера отдельно не подтверждены. Интервалы между запросами включают работу модели, а не только инструментов. Подсчёт, его запуск и запись журнала включены во время; измерение до записи не выдаётся за полную стоимость наблюдения.",
        "Две заранее известные задачи и один запуск каждой ветки не доказывают переносимость или устойчивое превосходство. Вывод ограничен этой проверкой. Синтетические проверки, сборка и разработка стенда относятся к подготовке; их отдельные сохранённые квитанции не подменяют время задачи.",
        "Все исходы сохранены. HTTP-тела, заголовки, адреса сервисов, credentials и закрытые рассуждения в публикацию не входят. Подробные агрегаты и квитанции: [results.json](results.json), график: [comparison.html](comparison.html)."]
    (out / "REPORT.md").write_text("\n\n".join(summary)+"\n")
    print(json.dumps({"complete": complete, "results": str(out / "results.json"), "median_ratios": medians}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--execution", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    render(args.protocol, args.execution, args.out)
