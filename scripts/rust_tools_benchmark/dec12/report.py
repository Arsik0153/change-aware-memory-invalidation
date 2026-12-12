"""Publish aggregate-only controlled replay receipts and a standalone Russian HTML."""
import argparse
import html
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from controlled import sha, save


def known_sum(values):
    values = list(values)
    return sum(values) if all(value is not None for value in values) else None


def publish(folders, out):
    out.mkdir(parents=True, exist_ok=False)
    runs = []
    table = []
    for folder in folders:
        analysis = json.loads((folder / "analysis.json").read_text())
        spec = json.loads((folder / "specification.json").read_text())
        rows = []
        for row in analysis["rows"]:
            counts = row["wire_counts"]["requests"]
            current = {"arm": row["arm"], "scenario": row["scenario"],
                "tool_execution_union_seconds": row["tool_execution_union_seconds"],
                "synthetic_round_interval_seconds": sum(row["round_intervals_seconds"]),
                "client_seconds": row["client_seconds"], "shared_arm_startup_seconds": row["shared_arm_startup_seconds"],
                "requests": row["requests"], "source_retrieval_success": row.get("source_retrieval_success"),
                "control_contract_passed": row.get("control_contract_passed"),
                "inventory_valid": row.get("tool_comparison_admitted"),
                "fatal_tool_errors": row.get("fatal_tool_errors"), "missing_item_errors": row.get("missing_item_errors"),
                "shell_fallbacks": row["shell_fallbacks"], "failed_shell_commands": row["summary"]["failed_commands"],
                "canonical_full_request_tokens_proxy": sum(c["canonical_total_tokens_proxy"] for c in counts),
                "actual_raw_request_tokens_proxy": known_sum(c.get("actual_raw_body_tokens_proxy") for c in counts),
                "repeated_tool_fields_tokens_proxy": sum(c["repeated_tool_fields_tokens_proxy"] for c in counts),
                "generated_function_calls_once_tokens_proxy": row.get("generated_function_calls_once_tokens_proxy"),
                "actual_raw_request_bytes": sum(t["raw_request_bytes"] for t in row["timeline"])}
            rows.append(current)
            label = "Обычные инструменты" if row["arm"] == "native" else "Rust " + spec.get("rust_profile", "context")
            table.append("<tr>" + "".join("<td>" + html.escape(str(value)) + "</td>" for value in (
                folder.name, spec.get("native_strategy", "direct"), row["scenario"], label,
                "да" if current["control_contract_passed"] else "нет",
                "да" if current["source_retrieval_success"] else "нет",
                f'{current["tool_execution_union_seconds"]:.4f}', f'{current["synthetic_round_interval_seconds"]:.4f}',
                current["requests"], current["repeated_tool_fields_tokens_proxy"], current["canonical_full_request_tokens_proxy"],
                current["actual_raw_request_bytes"], current["fatal_tool_errors"], current["missing_item_errors"], current["shell_fallbacks"])) + "</tr>")
        runs.append({"run_id": folder.name, "specification_sha256": sha(folder / "specification.json"),
                     "analysis_sha256": sha(folder / "analysis.json"), "rust_sha256": spec["rust_sha256"],
                     "opencode_sha256": spec["opencode_sha256"], "image": spec["image"],
                     "profile": spec.get("rust_profile", "context"), "native_strategy": spec.get("native_strategy", "direct"),
                     "real_model_calls": 0, "rows": rows, "capture_control": analysis.get("capture_control"),
                     "workflow": json.loads((folder / "workflow.json").read_text())})
    receipt = {"schema": "cami-dec12-controlled-public/1", "runs": runs, "real_model_calls": 0,
               "efficacy_claim_allowed": False, "actual_tool_provider_tokens": None, "provider_billed_tokens": None,
               "limitations": ["Авторские детерминированные ответы провайдера; реального вывода модели нет. Это проверка интеграции и структуры payload, не live результат.",
                   "o200k_base точно считает указанную сериализацию; это прокси, не сертифицированные токены gpt-6.1 или биллинг. Компонентные токенизации не аддитивны.",
                   "Полный запрос включает system/instructions и все schemas на каждой отправке. Tool-поля включают определения, вызовы и результаты с повторами; сгенерированные вызовы показаны отдельно один раз.",
                   "Время исполнения — объединение реальных tool ran→completed; интервал раунда включает синтетический SSE, framework и инструменты, без настоящего model inference.",
                   "Native direct пакетирует независимые reads одновременно. Отдельная сильная shell-ветка использует batched cat либо rg -F -C2. Сценарий поиска использует реальный исходник, но план вызовов authored, не слепое решение модели.",
                   "All-missing корректно диагностирует отсутствие и имеет source_retrieval_success=false у обеих сторон. Fatal ошибки и явные missing item учитываются отдельно.",
                   "Старые plumbing прогоны с иной готовностью/схемами не используются для сравнения задержек. Counter доказывает delivery только на локальном stub, не в live провайдере."]}
    save(out / "receipt.json", receipt)
    paragraphs = "".join("<p>" + html.escape(text) + "</p>" for text in receipt["limitations"])
    document = '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Контролируемая проверка инструментов OpenCode</title><style>body{font:15px system-ui,sans-serif;max-width:1600px;margin:32px auto;padding:0 18px;color:#17233b;background:#f8fafc}h1{font-size:27px}p{max-width:1100px;line-height:1.55}.notice{padding:16px;background:#fff2cf;border-left:5px solid #d88a00}.scroll{overflow:auto}table{border-collapse:collapse;background:white;width:100%;font-size:13px}th,td{text-align:left;padding:9px;border-bottom:1px solid #dde4ee;white-space:nowrap}th{background:#e8eef8}code{background:#e8eef8;padding:2px 4px}</style><h1>Контролируемая проверка инструментов OpenCode</h1><p class="notice"><strong>Реальных вызовов модели: 0. Превосходство 2× не установлено.</strong> Детерминированный локальный провайдер вызывает настоящие инструменты установленного OpenCode. Все числа ниже — диагностика этой интеграции; live результаты публикуются отдельно.</p>' + paragraphs + '<div class="scroll"><table><thead><tr>' + ''.join('<th>'+text+'</th>' for text in ['Прогон','Native стратегия','Сценарий','Ветка','Контракт','Исходник получен','Tool union, с','Раунд stub→stub, с','Запросы','Tool-поля, proxy tokens','Полный JSON, proxy tokens','Тело, байты','Fatal errors','Missing items','Shell fallback']) + '</tr></thead><tbody>' + ''.join(table) + '</tbody></table></div><p>Хеши бинарников, образов, протоколов и сводные данные: <code>receipt.json</code>. Ни исходящие HTTP-тела, ни заголовки, ни URL, ни закрытые рассуждения в этой публикации не содержатся.</p></html>'
    (out / "comparison.html").write_text(document)
    (out / "README.md").write_text("# Контролируемая диагностика\n\nРеальных вызовов модели: **0**. Сравнение не является live результатом или доказательством2×.\n\nОткройте `comparison.html`; агрегаты и хеши находятся в `receipt.json`.\n\n" + "\n\n".join(receipt["limitations"]) + "\n")
    print(json.dumps({"report": str(out), "real_model_calls": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="+", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    publish(args.runs, args.out)
