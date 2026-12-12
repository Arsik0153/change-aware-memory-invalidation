"""Offline development headroom audit. Reads old evidence; writes only beside this file."""
from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path
import re
import statistics

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
SOURCE = ROOT / "reports/rust-tools-diverse-hour-20261211/parent-final/receipt.json"
RETRIEVAL = {"read", "grep", "glob", "code_tools_code_context", "code_tools_code_read"}
MUTATION = {"patch", "edit", "write", "code_tools_code_apply"}
INSPECTION = re.compile(r"(?:^|[;&|]\s*|\s)(?:rg|ls|find|cat|head|tail|sed|grep)\b")
TEST = re.compile(r"\b(?:pytest|tox|unittest)\b")
CODE_WRITE = re.compile(r"\b(?:write_text|write_bytes|apply_patch)\b|\bsed\s+-i\b")


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def union(intervals):
    """Length of half-open interval union, in seconds; no overlap double count."""
    merged = []
    for start, end in sorted(intervals):
        assert end >= start
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return sum(end - start for start, end in merged) / 1000


def tokens(message):
    value = message["tokens"]
    return sum(value[k] for k in ("input", "output", "reasoning")) + sum(value["cache"].values())


def stats(values):
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def audit_attempt(attempt):
    path = Path(attempt["folder"]) / "attempt/evidence/messages.json"
    assert sha(path) == attempt["messages_sha256"], attempt["id"]
    assert sha(path.parents[1] / "result.json") == attempt["raw_result_sha256"]
    messages = load(path)
    assert len({m["id"] for m in messages}) == len(messages)
    assistant = [m for m in messages if m["type"] == "assistant"]
    users = [m for m in messages if m["type"] == "user"]
    idle = [m for m in messages if m["type"] == "idle"]
    assert len(users) == len(idle) == 1
    begin, end = users[0]["time"]["created"], idle[0]["time"]["created"]
    assert sum(tokens(m) for m in assistant) == attempt["tokens"]
    tools = []
    for index, message in enumerate(assistant):
        for part in message.get("content", []):
            if part.get("type") != "tool":
                continue
            name, state, tm = part["name"], part["state"], part["time"]
            assert begin <= tm["created"] <= tm["ran"] <= tm["completed"] <= end
            command = state.get("input", {}).get("command", "") if name == "shell" else ""
            assert not CODE_WRITE.search(command), "Review shell mutation classification"
            category = "retrieval" if name in RETRIEVAL else "mutation" if name in MUTATION else "other"
            if name == "shell":
                category = "shell_test" if TEST.search(command) else "shell_inspection" if INSPECTION.search(command) else "shell_other"
            payload = {key: state[key] for key in ("input", "content", "output") if key in state}
            tools.append({"name": name, "category": category, "round": index,
                          "start": tm["ran"], "created": tm["created"], "end": tm["completed"],
                          "payload_bytes": len(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()),
                          "status": state.get("status")})
    first_edit = min(t["start"] for t in tools if t["category"] == "mutation")
    edit_round = min(t["round"] for t in tools if t["category"] == "mutation")
    all_intervals = [(t["start"], t["end"]) for t in tools]
    retrieval = [t for t in tools if t["category"] in {"retrieval", "shell_inspection"}]
    # Generous bound erases the WHOLE shell inspection call and dispatch wait too.
    retrieval_intervals = [(t["start"], t["end"]) for t in retrieval]
    retrieval_envelopes = [(t["created"], t["end"]) for t in retrieval]
    nonretrieval_intervals = [(t["start"], t["end"]) for t in tools if t not in retrieval]
    total_union = union(all_intervals)
    retrieval_union = union(retrieval_intervals)
    retrieval_upper = union(retrieval_envelopes)
    message_union = union([(m["time"]["created"], m["time"]["completed"]) for m in assistant])
    history_unique = sum(t["payload_bytes"] for t in tools)
    history_replay = sum(t["payload_bytes"] * (len(assistant) - 1 - t["round"]) for t in tools)
    total_tokens = attempt["tokens"]
    preedit = sum(tokens(m) for m in assistant if m["time"]["completed"] < first_edit)
    through_edit = sum(tokens(m) for m in assistant[:edit_round + 1])
    return {
        "id": attempt["id"], "task": attempt["task_id"], "arm": attempt["arm"],
        "repository": attempt["repository"], "phase": attempt["phase"],
        "source_messages": str(path.relative_to(ROOT)), "messages_sha256": sha(path),
        "full_seconds": attempt["full_seconds"], "client_seconds": attempt["client_seconds"],
        "user_to_idle_seconds": (end - begin) / 1000, "assistant_rounds": len(assistant),
        "tool_rounds": len({t["round"] for t in tools}),
        "retrieval_rounds": len({t["round"] for t in retrieval}),
        "tools_by_name": dict(collections.Counter(t["name"] for t in tools)),
        "tools_by_category": dict(collections.Counter(t["category"] for t in tools)),
        "tool_sum_seconds": sum(t["end"] - t["start"] for t in tools) / 1000,
        "tool_union_seconds": total_union, "retrieval_union_seconds": retrieval_union,
        "retrieval_exclusive_seconds": total_union - union(nonretrieval_intervals),
        "retrieval_with_dispatch_union_seconds": retrieval_upper,
        "category_union_seconds": {category: union([(t["start"], t["end"]) for t in tools if t["category"] == category])
                                   for category in sorted({t["category"] for t in tools})},
        "non_tool_user_wait_seconds": (end - begin) / 1000 - total_union,
        "tool_union_share_user_wait": total_union / ((end - begin) / 1000),
        "assistant_envelope_seconds": message_union,
        "assistant_outside_tool_seconds": message_union - total_union,
        "between_assistant_envelopes_seconds": (end - begin) / 1000 - message_union,
        "tokens": total_tokens, "cache_read": attempt["token_components"]["cache_read"],
        "cache_read_share": attempt["token_components"]["cache_read"] / total_tokens,
        "tokens_before_first_edit_completed_rounds": preedit,
        "tokens_through_first_edit_round": through_edit,
        "preedit_token_share_lower": preedit / total_tokens,
        "preedit_token_share_inclusive_upper": through_edit / total_tokens,
        "seconds_until_first_edit": (first_edit - begin) / 1000,
        "tool_payload_unique_raw_bytes": history_unique,
        "tool_payload_history_replay_opportunity_raw_bytes": history_replay,
        "history_replay_opportunity_factor": history_replay / history_unique,
        "if_zero_retrieval_latency_full_floor_seconds": attempt["full_seconds"] - retrieval_upper,
        "if_zero_all_tool_execution_full_floor_seconds": attempt["full_seconds"] - total_union,
        "zero_retrieval_max_speedup": attempt["full_seconds"] / (attempt["full_seconds"] - retrieval_upper),
        "zero_all_tool_execution_max_speedup": attempt["full_seconds"] / (attempt["full_seconds"] - total_union),
    }


def main():
    assert union([(0, 1000), (500, 1500), (2000, 2500)]) == 2
    source = load(SOURCE)
    rows = [audit_attempt(a) for a in source["attempts"]]
    assert len(rows) == 20 and len({r["id"] for r in rows}) == 20
    pairs = []
    for task in sorted({r["task"] for r in rows}):
        pair = {r["arm"]: r for r in rows if r["task"] == task}
        n, r = pair["native"], pair["rust"]
        pairs.append({"task": task, "rounds_native": n["assistant_rounds"], "rounds_rust": r["assistant_rounds"],
                      "observed_full_ratio": r["full_seconds"] / n["full_seconds"],
                      "zero_rust_retrieval_floor_ratio": r["if_zero_retrieval_latency_full_floor_seconds"] / n["full_seconds"],
                      "zero_rust_all_tool_execution_floor_ratio": r["if_zero_all_tool_execution_full_floor_seconds"] / n["full_seconds"],
                      "additional_seconds_to_half_native_after_zero_retrieval": max(0, r["if_zero_retrieval_latency_full_floor_seconds"] - n["full_seconds"] / 2)})
    keys = ["assistant_rounds", "retrieval_rounds", "tool_union_seconds", "retrieval_union_seconds",
            "retrieval_with_dispatch_union_seconds", "non_tool_user_wait_seconds", "tool_union_share_user_wait", "seconds_until_first_edit",
            "preedit_token_share_lower", "preedit_token_share_inclusive_upper", "cache_read_share",
            "history_replay_opportunity_factor", "zero_retrieval_max_speedup", "zero_all_tool_execution_max_speedup"]
    arms = {}
    for arm in ("native", "rust"):
        group = [r for r in rows if r["arm"] == arm]
        arms[arm] = {key: stats([r[key] for r in group]) for key in keys}
        arms[arm]["tools_by_category_total"] = dict(sum((collections.Counter(r["tools_by_category"]) for r in group), collections.Counter()))
        arms[arm]["total_tokens"] = sum(r["tokens"] for r in group)
        arms[arm]["cache_read_share_total"] = sum(r["cache_read"] for r in group) / arms[arm]["total_tokens"]
    result = {"schema": "cami-offline-headroom/1", "classification": "Development diagnosis only; not prospective confirmation",
              "source_receipt_sha256": sha(SOURCE), "analysis_sha256": sha(Path(__file__)),
              "attempts": rows, "pairs": pairs, "arms": arms,
              "paired_observed_full_ratio": stats([p["observed_full_ratio"] for p in pairs]),
              "paired_zero_rust_retrieval_floor_ratio": stats([p["zero_rust_retrieval_floor_ratio"] for p in pairs]),
              "paired_zero_rust_all_tool_execution_floor_ratio": stats([p["zero_rust_all_tool_execution_floor_ratio"] for p in pairs]),
              "limitations": [
                  "Old authored Python tasks, one observation per arm; original admission race and post-start continuation remain.",
                  "Tool timestamps are saved OpenCode wall-clock milliseconds, not a new monotonic trace; provider and CPU time are not isolated.",
                  "Non-tool time includes inference, queue, transport, tool-argument generation and runtime overhead; it is not pure model CPU or active human time.",
                  "Shell inspection classification uses visible command syntax; whole mixed inspection/status call is counted generously as retrieval, not causally proven fallback.",
                  "Zero-latency floors hold all other behavior fixed; fewer rounds could change behavior, so these are Amdahl-style local bounds, not predicted optimized outcomes.",
                  "Cache read is observed normalized usage, not exact repeated-tool tokens or provider cost. Cache may contain user/system/schema content too.",
                  "Replay opportunity assumes each old normalized tool payload persists in each later round; actual provider serialization is missing. Raw byte proxy, never token claim.",
                  "Usage cannot split within a round; before-first-edit shares are completed-round lower and inclusive-first-edit-round upper bounds."]}
    (OUT / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    floor = result["paired_zero_rust_retrieval_floor_ratio"]["median"]
    lines = ["# Резерв ускорения: 20 старых сессий 11 декабря", "",
             "Автономная диагностика для разработки; продукт, старые свидетельства и измерительный стенд не менялись. Новых моделей и сборок нет.", "",
             f"Устранение всей наблюдаемой задержки Rust-чтения/поиска вместе с ожиданием диспетчеризации и целыми shell-вызовами исследования даёт медианно лишь {arms['rust']['zero_retrieval_max_speedup']['median']:.3f}× ускорения текущего варианта. Медиана нижней границы Rust/native остаётся {floor:.4f}, далеко от 0,5.",
             "Граница предполагает неизменность всех остальных действий. Она ограничивает выигрыш от ускорения вызовов, но не от сокращения модельных раундов.", "",
             "| Медиана по 10 сессиям стороны | Native | Rust |", "|---|---:|---:|"]
    for key in keys:
        lines.append(f"| {key} | {arms['native'][key]['median']:.4f} | {arms['rust'][key]['median']:.4f} |")
    lines += ["", "| Задача | Раунды N/R | Полное время Rust/native | Граница после устранения задержки Rust-чтения/поиска |", "|---|---:|---:|---:|"]
    for pair in pairs:
        lines.append(f"| {pair['task']} | {pair['rounds_native']}/{pair['rounds_rust']} | {pair['observed_full_ratio']:.4f} | {pair['zero_rust_retrieval_floor_ratio']:.4f} |")
    lines += ["", "`result.json` содержит все 20 строк, объединённые интервалы, категории shell-вызовов, расход до первой правки и хеши источников.",
              "`category_union_seconds` могут пересекаться; складывать категории нельзя. Граница чтения/поиска щедро удаляет весь исследовательский shell-вызов и ожидание диспетчеризации.", "",
              "`cache_read_share` — наблюдаемый расход чтения кэша, не точная атрибуция повторённых токенов инструментов. `history_replay_opportunity_factor` — лишь возможность повторной передачи нормализованных сырых байтов содержимого инструментов, без схем.",
              "Границы доли токенов до первой правки: завершённые до неё раунды / с включением всего первого раунда правки; точного разделения внутри раунда нет. Все shell-команды здесь однострочные без перенаправления вывода; записи исходников через shell не обнаружены. Создание/очистка временных каталогов не считается правкой кода.", "",
              "Медиана объединения всех интервалов инструментов: 3,8265 с у native и 3,9790 с у Rust; длинные тестовые вызовы дают максимум 56,72/31,677 с. Остаток ожидания пользователя не является чистым CPU модели: там также очередь, транспорт, генерация аргументов и накладные расходы.",
              f"Суммарная доля чтения кэша: {arms['native']['cache_read_share_total']:.2%} native, {arms['rust']['cache_read_share_total']:.2%} Rust. Без сериализованных запросов нельзя отделить повторённые ответы инструментов от системного/пользовательского текста и схем.", "",
              "Изменение с достаточным потенциальным масштабом должно сокращать раунды или повторный контекст во всём эпизоде. Перспективны согласованный пакет поиска/чтения/правки, частичные результаты без потери успешных элементов, справедливое распределение бюджета и компактная проверяемая передача уже полученных фактов. Сокращение активной истории требует точного восстановления и отдельной проверки качества. Это гипотезы; старые трассы не доказывают их эффект.",
              "Простая полировка задержки чтения недостаточна. Число раундов Rust уже не меньше native, а большая часть токенов приходит после первого раунда правки. Сжатие контекста не срабатывало, старые обмены политикой сохранения истории не удалялись; эффективность существующего межходового механизма на этих одноходовых задачах не проверена.", "",
              "Воспроизведение: `python3 reports/rust-tools-2x-dec12/headroom/analyze.py`.", "", "Ограничения:", ""]
    lines += [f"- {item}" for item in result["limitations"]]
    (OUT / "README.md").write_text("\n".join(lines) + "\n")
    print(json.dumps({"arms": arms, "paired_zero_rust_retrieval_floor_ratio": result["paired_zero_rust_retrieval_floor_ratio"]}, indent=2))


if __name__ == "__main__":
    main()
