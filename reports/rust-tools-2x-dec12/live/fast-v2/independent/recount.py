"""Read-only independent recount; public output is aggregates and digests only.

Run only after the measurement owner declares all evidence writers stopped.
Never reads credentials, private state, auth databases, or raw diagnostic logs.
"""
import hashlib
import json
import os
from pathlib import Path
import stat

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
PROTOCOL = ROOT / "runs/dec12-live-fast-freeze/protocol.json"
EXECUTION = ROOT / "runs/dec12-live-fast-execution"
EXPECTED = "23905874f8c5931afe857d5a77e1c3dced768fce40a7ffcf4ca13eecb51bea83"


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root):
    root = Path(root)
    result = {}
    for folder, directories, filenames in os.walk(root, followlinks=False):
        if Path(folder) == root:
            directories[:] = [name for name in directories if name != ".git"]
        for name in directories + filenames:
            path = Path(folder) / name
            info = path.lstat()
            relative = path.relative_to(root).as_posix()
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(path)
                result[relative] = {"mode": "120000", "target": target,
                                    "sha256": hashlib.sha256(os.fsencode(target)).hexdigest()}
            elif stat.S_ISREG(info.st_mode):
                assert info.st_nlink == 1
                result[relative] = {"mode": "100755" if info.st_mode & 0o111 else "100644",
                                    "sha256": sha(path), "bytes": info.st_size}
            else:
                assert stat.S_ISDIR(info.st_mode)
    return result


def instruction_files(task):
    names = {"agents.md", "claude.md", "context.md", "gemini.md", "instructions.md", "rules.md",
             ".cursorrules", ".windsurfrules", ".clinerules", "opencode.json", "opencode.jsonc"}
    return sorted(path for path in task["fixture_inventory"]
                  if Path(path).name.lower() in names
                  or path.startswith((".opencode/", ".cursor/rules/", ".github/instructions/"))
                  or path.endswith(".instructions.md")
                  or path == ".github/copilot-instructions.md")


def main():
    assert sha(PROTOCOL) == EXPECTED == load(PROTOCOL.with_name("seal.json"))["sha256"]
    p = load(PROTOCOL)
    assert load(EXECUTION / "protocol-binding.json")["protocol_sha256"] == EXPECTED
    assert (EXECUTION / "STOPPED.json").exists()
    for field in ("runtime_pins", "dec12_source_pins", "source_pins"):
        for name, expected in p[field].items():
            path = Path(name) if Path(name).is_absolute() else ROOT / name
            assert sha(path) == expected, str(path)
    assert sha(Path(p["rust_binary"])) == p["rust_sha256"]
    assert sha(Path(p["opencode_binary"])) == p["opencode_sha256"]
    tasks = {t["id"]: t for t in p["tasks"]}
    for t in tasks.values():
        assert inventory(t["fixture"]) == t["fixture_inventory"]
        for name, expected in t["asset_hashes"].items():
            assert sha(Path(name)) == expected
    assert p["configurations"]["native"]["permissions"] == p["configurations"]["rust"]["permissions"]
    rows = []
    receipts = []
    for attempt in p["attempts"]:
        folder = EXECUTION / attempt["id"]
        row = {"id": attempt["id"], "arm": attempt["arm"], "task_id": attempt["task_id"]}
        if not folder.exists():
            rows.append({**row, "status": "not_started", "quality": None, "normalized_usage": None,
                         "full_seconds": None, "model_rounds": None, "tool_union_seconds": None})
            continue
        result = load(folder / "result.json")
        transfer_path = folder / "credential-transfer.json"
        # Only the safe metadata receipt is read, never either pipe body/private state.
        transfer = load(transfer_path)
        assert transfer["status"] == "failed" and transfer["credential_body_saved"] is False
        assert transfer["credential_body_decoded"] is False
        assert result["error"] == "AssertionError: credential import failed"
        assert result["container_cleanup_proven"] and result["state_removed"]
        assert not (folder / "private-state").exists()
        assert load(folder / "container-remove.json")["returncode"] == 0
        assert not (folder / "worker-process.json").exists()
        assert not (folder / "evidence/messages.json").exists()
        assert not (folder / "evidence/provider-request-counts.jsonl").exists()
        assert not (folder / "grade-result.json").exists()
        assert load(folder / "launch.json")["returncode"] == 0
        inv = inventory(folder / "workspace")
        assert inv == tasks[attempt["task_id"]]["fixture_inventory"]
        flags = load(folder / "request-inventory-verification.json")
        assert flags["requests"] == 0 and flags["passed"] is False
        assert result["observed_tokens"] is None and not result["usage_complete"]
        row.update(status="setup_failed_before_worker", operational=False, quality=None,
                   original_wrapper_quality=result["quality"], normalized_usage=None,
                   scheduled_model_sessions_started=0, model_rounds=0, tool_union_seconds=0,
                   full_seconds=load(folder / "timing.json")["seconds"], phases=result["phases"],
                   credential_transfer={k: transfer[k] for k in ("status", "export_returncode", "import_returncode",
                       "import_stdout_bytes", "import_stderr_bytes", "wall_seconds", "credential_body_saved", "credential_body_decoded")},
                   production_source_changes=0, test_or_configuration_changes=0,
                   container_cleanup_receipt_passed=True, private_state_removed=True,
                   first_edit=None, shell_calls=0,
                   model_comparison_available=False)
        for name in ("result.json", "timing.json", "start.json", "credential-transfer.json", "launch.json",
                     "container-remove.json", "publication.json", "request-inventory-verification.json"):
            receipts.append({"path": str((folder / name).relative_to(ROOT)), "sha256": sha(folder / name)})
        rows.append(row)
    assert len(rows) == 4 and [r["status"] for r in rows] == ["setup_failed_before_worker"] + ["not_started"] * 3
    monitor_path = EXECUTION / "resource-monitor.json"
    samples = load(monitor_path)
    rates = [(b["swap_io_bytes"] - a["swap_io_bytes"]) / ((b["monotonic_ns"] - a["monotonic_ns"]) / 1e9)
             for a, b in zip(samples, samples[1:])]
    assert len(samples) == 7 and all(rate > 16 * 1024**2 for rate in rates[-5:])
    assert samples[-1]["monotonic_ns"] - samples[-6]["monotonic_ns"] >= 4_000_000_000
    resources = {"samples": len(samples), "minimum_available_MiB": min(r["MemAvailable"] for r in samples) / 2**20,
                 "minimum_free_disk_GiB": min(r["free_disk_bytes"] for r in samples) / 2**30,
                 "maximum_retained_evidence_MiB": max(r["evidence_bytes"] for r in samples) / 2**20,
                 "swap_free_change_MiB": (samples[-1]["SwapFree"] - samples[0]["SwapFree"]) / 2**20,
                 "swap_io_last_five_MiB_per_second": [rate / 2**20 for rate in rates[-5:]],
                 "frozen_sustained_total_swap_guard_satisfied": True,
                 "ordinary_memory_disk_evidence_floors_satisfied": all(
                     r["MemAvailable"] >= 512 * 1024**2 and r["free_disk_bytes"] >= 5 * 1024**3
                     and r["evidence_bytes"] < 2 * 1024**3 for r in samples),
                 "swap_direction_and_PSI_recorded": False}
    cleanup_paths = list(EXECUTION.glob("network-*/network-cleanup.json"))
    assert len(cleanup_paths) == 1
    cleanup = load(cleanup_paths[0])
    assert len(cleanup) == 2 and all(r.get("returncode") == 0 or r.get("absent") is True for r in cleanup)
    workflow = load(EXECUTION / "invocation-workflow.json")
    assert workflow["preflight"] is False
    native_permissions = p["configurations"]["native"]["permissions"]
    assert native_permissions == [{"action": "*", "resource": "*", "effect": "allow"},
                                  {"action": "external_directory", "resource": "*", "effect": "deny"}]
    result = {"schema": "cami-dec12-independent-original-stop/1", "audit_script_sha256": sha(Path(__file__)),
              "protocol_sha256": EXPECTED, "all_pinned_assets_and_fixtures_unchanged": True,
              "run": str(EXECUTION.relative_to(ROOT)), "attempts": rows,
              "schedule": {"planned": 4, "setup_attempted": 1, "worker_started": 0, "not_started": 3,
                           "coding_model_requests_started_by_runner": 0},
              "invocation_seconds": workflow["seconds"], "attempt_full_seconds": rows[0]["full_seconds"],
              "normalized_provider_usage": None, "tool_attributable_provider_tokens": None,
              "paired_time_or_token_ratio": None, "quality_comparison": None,
              "resources": resources, "network_cleanup_receipt_passed": True,
              "instruction_and_permissions_audit": {
                  "tasks": [{"task": t["id"], "repository": t["repository"],
                             "nested_or_root_agent_rule_files": instruction_files(t),
                             "ordinary_contribution_guides": sorted(path for path in t["fixture_inventory"]
                                 if "contributing" in path.lower())} for t in p["tasks"]],
                  "frozen_permissions_identical": True, "frozen_permissions": native_permissions,
                  "scope": "Filename inventory and explicit frozen permissions, not universal equivalence of native read instruction loading or permission hooks.",
                  "interpretation": "Neither selected fixture contains AGENTS.md/CLAUDE.md/CONTEXT.md or other detected agent rule files; nested-instruction acquisition divergence is inapplicable here. Ordinary CONTRIBUTING guides remain in both identical fixtures and are available through explicit reads. No selective in-workspace read deny is configured; Rust enforces the workspace root independently. Broader native instruction-loading/permission-hook equivalence remains unproved. No worker tool permission was exercised in this stopped series."},
              "failure_interpretation": {
                  "observed_stage": "Credential pipe before worker launch; exporter failed with code 1 and importer exited with code 137.",
                  "resource_guard": "Frozen total swap IO condition is satisfied despite high available RAM and growing SwapFree. Consistent with a guard stop; not proof of thrashing or OOM.",
                  "causality_limit": "No separate swap-in/out, PSI, child exit timestamps or OOM evidence. Export also failed; guard cannot be declared the sole cause.",
                  "stop_receipt_limit": "Outer RuntimeError overwrote the first resource STOPPED reason; original monitor samples are retained and independently recomputed."},
              "recommendation": "Repair and admit credential/resource plumbing before product optimization; no model efficacy evidence exists from this series.",
              "receipts": receipts + [{"path": str(path.relative_to(ROOT)), "sha256": sha(path)} for path in
                  [monitor_path, EXECUTION / "STOPPED.json", EXECUTION / "protocol-binding.json",
                   EXECUTION / "invocation-workflow.json", cleanup_paths[0]]],
              "limits": ["Observed normalized usage stays null, preserving the original incomplete telemetry; absence of scheduled model invocation does not certify external provider billing.",
                         "Cleanup verified from owned receipts and absent private-state paths; reviewer did not invoke Docker or inspect credentials.",
                         "No model rounds, source retrieval, generated patches or paid tool-work costs exist to compare. Raw source, reasoning, credentials and diagnostic bodies are not published."]}
    (HERE / "stopped-original.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    paragraphs = [
        "# Независимый аудит исходной остановки",
        "Сравнение не состоялось. Первая попытка со встроенными инструментами остановилась при переносе доступа, до запуска рабочего процесса с моделью. Остальные три попытки не стартовали.",
        f"Первая попытка заняла {rows[0]['full_seconds']:.6f} с, весь запуск с сетью и очисткой — {workflow['seconds']:.6f} с. Из них перенос доступа занял {rows[0]['phases']['credential_transfer_seconds']:.6f} с. Эти затраты сохраняются отдельно от возможного продолжения.",
        "Стенд не дошёл до отправки задания модели. Наблюдаемый расход токенов в исходной квитанции остаётся `null`: отсутствие телеметрии не означает нулевой счёт провайдера. Сравнить скорость, токены или качество решений нельзя.",
        f"Условие защиты по общей активности swap выполнено на пяти интервалах: {', '.join(f'{v:.2f}' for v in resources['swap_io_last_five_MiB_per_second'])} MiB/s. Однако доступной RAM было не менее {resources['minimum_available_MiB']:.2f} MiB, а свободное место в swap выросло на {resources['swap_free_change_MiB']:.2f} MiB. Возможен обычный возврат страниц в память; нехватка памяти и постоянная перегрузка swap не доказаны.",
        "Код завершения экспорта доступа — 1, импорта — 137. Время отказа экспорта неизвестно, поэтому нельзя объяснить всё одной защитой swap. Первичная причина остановки была перезаписана последующей ошибкой RuntimeError; вывод об условии защиты восстановлен по неизменённым замерам и коду.",
        "Исходники первой попытки совпадают с закреплённой копией. Правок и внешней оценки качества нет; исходная отметка quality=false означает операционный отказ. Квитанции удаления контейнера и сети положительны, приватная директория отсутствует. Рецензент не запускал Docker и не читал реквизиты доступа.",
        "В обоих проектах нет AGENTS.md, CLAUDE.md, CONTEXT.md и других обнаруженных правил агентов. Обычные руководства CONTRIBUTING доступны обеим сторонам. Разрешения одинаковы: все действия разрешены, внешний каталог запрещён; отдельных запретов чтения внутри проекта нет. Различие автоматической загрузки вложенных правил здесь неприменимо. Общая эквивалентность MCP и встроенных проверок разрешений на других проектах этим не доказана.",
        "Для продолжения нужно отдельное дополнение: прежние задачи, порядок, продукт, модель, тесты и метрики; меняется только неисправная процедура подготовки и защиты ресурсов. Сначала проверить её без модели и закрепить новые хеши. Сохранить исходную остановку и её затраты; не выбирать задачи или повторы по будущим результатам.",
        "Предлагаемая защита сохраняет жёсткие пределы RAM, диска и контейнера. Возврат страниц из swap учитывается отдельно; остановка по длительной активности связывается с выгрузкой страниц и реальным давлением памяти. Первая причина остановки сохраняется. Правило одинаково для обеих сторон.",
        "Основное направление сейчас — надёжный перенос доступа и корректная защита ресурсов. Данных для следующей оптимизации fast эта остановка не дала.",
        "Пересчёт: `python3 reports/rust-tools-2x-dec12/live/fast-v2/independent/recount.py`. Агрегаты, хеши и ограничения — в `stopped-original.json`. Исходные тела запросов, рассуждения и реквизиты не публикуются.",
    ]
    (HERE / "STOPPED.md").write_text("\n\n".join(paragraphs) + "\n")
    print(json.dumps({"status": "independent stopped-series audit complete", "protocol_sha256": EXPECTED,
                      "scheduled_model_requests_started": 0, "observed_usage": None,
                      "audit_sha256": sha(HERE / "stopped-original.json")}, indent=2))


if __name__ == "__main__":
    main()
