"""Small public progress receipt; never inspect private active-session state."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / "runs/selective-isolated"
REPORT = ROOT / "reports/selective-context-20261115/isolated"


def main():
    summary = []
    for phase in ["development-v2", "final", "warm"]:
        protocol = REPORT / phase / "protocol.json"
        if not protocol.exists():
            continue
        attempts = json.loads(protocol.read_text())["attempts"]
        results = [
            json.loads((RUN / phase / "attempts" / a["id"] / "result.json").read_text())
            for a in attempts
            if (RUN / phase / "attempts" / a["id"] / "timing.json").exists()
        ]
        summary.append(
            {
                "phase": phase,
                "complete": len(results),
                "scheduled": len(attempts),
                "quality_pass": sum(r["quality"] is True for r in results),
                "operational": sum(r["operational"] is True for r in results),
            }
        )
    active_log = REPORT / "study-pipeline-resumed.log"
    if not active_log.exists():
        active_log = REPORT / "study-pipeline.log"
    log = active_log.read_text()[-3000:]
    if "--brief" in sys.argv:
        names = {"development-v2": "Разработка", "final": "Финал", "warm": "Последовательный опыт"}
        print(
            "; ".join(
                f"{names[s['phase']]} {s['complete']}/{s['scheduled']} (качество {s['quality_pass']}, аудит {s['operational']})"
                for s in summary
            )
        )
        if "Traceback (most recent call last)" in log or "CalledProcessError" in log:
            print("Ошибка очереди: требуется разбор.")
        if "ALL_SEALED_STUDIES_COMPLETED" in log:
            print("Все запланированные опыты завершены.")
        return
    print(
        json.dumps(
            {
                "studies": summary,
                "pipeline_error": "Traceback (most recent call last)" in log
                or "CalledProcessError" in log,
                "pipeline_complete": "ALL_SEALED_STUDIES_COMPLETED" in log,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
