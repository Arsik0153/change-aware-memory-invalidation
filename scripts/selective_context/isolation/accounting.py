"""Retain every started model session, including superseded experiments and controls."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/selective-context-20261115"
RUN = ROOT / "runs/selective-isolated"
SPEC = importlib.util.spec_from_file_location(
    "accounting_study", Path(__file__).with_name("study.py")
)
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


def load(path):
    return json.loads(path.read_text())


def total(parts):
    return (
        sum(parts.values())
        if isinstance(parts, dict) and all(type(v) in (int, float) for v in parts.values())
        else None
    )


def main():
    rows = []
    amendment_path = REPORT / "isolated/final/controller-amendment.json"
    failures = load(amendment_path)["pre_admission_failures"] if amendment_path.exists() else []
    for row in load(REPORT / "pilot-results.json")["rows"]:
        rows.append(
            {
                "experiment": "pilot",
                "id": f"{row['rep']}-{row['arm']}",
                "seconds": row["seconds"],
                "tokens": row["tokens"],
                "known_tokens": row["tokens"],
                "usage_complete": row["usage_complete"],
                "scope": "One development task; no heldout efficacy claim.",
            }
        )
    for row in load(REPORT / "final/interrupted-accounting.json")["attempts"]:
        terminal = row.get("terminal") or {}
        telemetry = terminal.get("telemetry") or {}
        complete = telemetry.get("complete", False) and terminal.get("execution") == "success"
        rows.append(
            {
                "experiment": "invalid-host-final",
                "id": row["id"],
                "seconds": row["full_seconds"],
                "tokens": total(telemetry.get("total")) if complete else None,
                "known_tokens": total(telemetry.get("known_subtotal")),
                "usage_complete": complete,
                "scope": "Interrupted and excluded: hidden fixture filesystem isolation not established.",
            }
        )
    for row in load(REPORT / "isolated/development/interrupted-accounting.json")["rows"]:
        rows.append(
            {
                "experiment": "interrupted-native-development",
                "id": row["attempt"],
                **{
                    k: row.get(v)
                    for k, v in [
                        ("seconds", "full_seconds"),
                        ("tokens", "tokens"),
                        ("known_tokens", "known_tokens"),
                        ("usage_complete", "usage_complete"),
                    ]
                },
                "scope": "Superseded algorithm; all attempts retained, including missing final pipeline time.",
            }
        )
    for admission in sorted(
        (RUN / "native-admission").glob("*/session/evidence/model-admission.json")
    ):
        folder = admission.parents[2]
        result = load(folder / "result.json") if (folder / "result.json").exists() else {}
        usage = study.usage_from(admission.parent)
        rows.append(
            {
                "experiment": "real-provider-control",
                "id": folder.name,
                "seconds": result.get("seconds"),
                **{k: usage.get(k) for k in ["tokens", "known_tokens", "usage_complete"]},
                "scope": "Admission cost outside primary trial. Includes rejected unsupported parameter and over-capacity errors; missing usage is unknown.",
            }
        )
    for phase in ["development-v2", "final", "warm"]:
        for admitted in sorted(
            (RUN / phase / "attempts").glob("*/session/evidence/model-admission.json")
        ):
            folder = admitted.parents[2]
            result = (
                load(folder / "result.json")
                if (folder / "result.json").exists()
                else study.usage_from(admitted.parent)
            )
            timing = load(folder / "timing.json") if (folder / "timing.json").exists() else {}
            rows.append(
                {
                    "experiment": phase,
                    "id": folder.name,
                    "seconds": timing.get("seconds"),
                    **{k: result.get(k) for k in ["tokens", "known_tokens", "usage_complete"]},
                    "scope": "Sealed experiment; all started sessions, including unfinished/failed, never replaced.",
                }
            )
            for failure in failures if phase == "final" else []:
                if folder.name == failure["id"] and rows[-1]["seconds"] is not None:
                    archived = RUN / failure["archive"]
                    gap = (
                        load(folder / "start.json")["time_ns"]
                        - load(archived / "start.json")["time_ns"]
                    ) / 1e9
                    assert gap >= 0
                    rows[-1]["controller_repair_gap_seconds"] = gap
                    rows[-1]["seconds"] += gap
        # Warm worker writes a durable per-turn admission rather than the cold one.
        if phase == "warm":
            for admitted in sorted(
                (RUN / phase / "attempts").glob("*/session/evidence/turns/1/admission.json")
            ):
                folder = admitted.parents[4]
                result = (
                    load(folder / "result.json")
                    if (folder / "result.json").exists()
                    else study.usage_from(folder / "session/evidence")
                )
                timing = load(folder / "timing.json") if (folder / "timing.json").exists() else {}
                rows.append(
                    {
                        "experiment": phase,
                        "id": folder.name,
                        "seconds": timing.get("seconds"),
                        **{k: result.get(k) for k in ["tokens", "known_tokens", "usage_complete"]},
                        "admitted_user_turns": len(
                            list((folder / "session/evidence/turns").glob("*/admission.json"))
                        ),
                        "scope": "One fresh session, up to three chronological turns. Cumulative tokens counted once.",
                    }
                )
    identities = [(r["experiment"], r["id"]) for r in rows]
    assert len(identities) == len(set(identities)), "duplicate model session accounting"
    summary = {}
    for experiment in dict.fromkeys(r["experiment"] for r in rows):
        group = [r for r in rows if r["experiment"] == experiment]
        summary[experiment] = {
            "started_sessions": len(group),
            "known_time_subtotal_seconds": sum(r["seconds"] or 0 for r in group),
            "missing_full_time_sessions": sum(r["seconds"] is None for r in group),
            "known_observed_token_subtotal": sum(r.get("known_tokens") or 0 for r in group),
            "unknown_full_usage_sessions": sum(r["tokens"] is None for r in group),
            "full_seconds": sum(r["seconds"] for r in group)
            if all(r["seconds"] is not None for r in group)
            else None,
            "full_tokens": sum(r["tokens"] for r in group)
            if all(r["tokens"] is not None for r in group)
            else None,
        }
    value = {
        "schema": "cami-all-attempt-accounting/1",
        "sessions": rows,
        "summary": summary,
        "started_sessions": len(rows),
        "pre_admission_controller_failures": [
            {
                **f,
                "recorded_failure": load(RUN / f["archive"] / "result.json"),
                "model_calls": 0,
                "observed_model_tokens": 0,
                "cost_inclusion": "Non-additive record: failure and repair downtime are folded into the affected final session latency.",
            }
            for f in failures
        ],
        "known_observed_token_subtotal": sum(r.get("known_tokens") or 0 for r in rows),
        "full_rd_time_seconds": None,
        "limits": [
            "Global research/development/setup wall time was not fully instrumented, so no complete R&D total is claimed.",
            "This ledger counts software-under-test model sessions. Coordinator and design-review agent usage is not available here; complete research token/billing cost remains unknown.",
            "Known subtotals are lower bounds, not zero-imputed full costs. All reported components include cache read.",
            "Native provider normalizer erases missingness; subscription billing, opaque retries and unreported server work are not certified.",
            "Synthetic-provider composition proofs and boundary/admission grader checks make zero real model calls.",
            "Historical v2 journals were read for diagnosis; their already-existing model calls are not new calls in this study.",
        ],
    }
    (REPORT / "isolated/all-attempt-accounting.json").write_text(json.dumps(value, indent=2) + "\n")
    print(json.dumps({"started_sessions": len(rows), "summary": summary}))


if __name__ == "__main__":
    main()
