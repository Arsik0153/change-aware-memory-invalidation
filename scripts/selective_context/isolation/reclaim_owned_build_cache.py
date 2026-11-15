"""Reclaim only this study's wheel-build cache; retain every exported image and wheel."""

import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/selective-context-20261115/isolated"


def main():
    records = [
        json.loads(line)
        for line in subprocess.check_output(
            ["docker", "buildx", "du", "--format", "json"], text=True
        ).splitlines()
    ]
    selected = {
        r["ID"]
        for r in records
        if "COPY cami-0.1.0-py3-none-any.whl /tmp/cami.whl" in r["Description"]
    }
    assert selected, "No uniquely identified study wheel cache"
    previous = set()
    while selected != previous:
        previous = selected.copy()
        selected.update(r["ID"] for r in records if selected.intersection(r.get("Parents") or []))
    owned = [r for r in records if r["ID"] in selected]
    images = {
        r["image"] for p in REPORT.glob("native-runtime*.json") for r in [json.loads(p.read_text())]
    }
    before = {
        i: subprocess.check_output(
            ["docker", "image", "inspect", i, "--format", "{{.Id}}"], text=True
        ).strip()
        for i in images
    }
    results = []
    # Children release their references before parents. ID filters cannot select
    # unrelated applications or ancestor build caches.
    remaining = {r["ID"]: r for r in owned}
    while remaining:
        leaves = [
            i
            for i in remaining
            if not any(i in (r.get("Parents") or []) for r in remaining.values())
        ]
        assert leaves
        for identity in leaves:
            result = subprocess.run(
                ["docker", "buildx", "prune", "--force", "--filter", "id=" + identity],
                capture_output=True,
                text=True,
            )
            results.append(
                {
                    "id": identity,
                    "returncode": result.returncode,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }
            )
            del remaining[identity]
            assert result.returncode == 0
    after = {
        i: subprocess.check_output(
            ["docker", "image", "inspect", i, "--format", "{{.Id}}"], text=True
        ).strip()
        for i in images
    }
    assert before == after
    value = {
        "time_ns": time.time_ns(),
        "selected_records": owned,
        "results": results,
        "exported_images_unchanged": before,
        "scope": "Only descendants of this study native-wheel COPY cache. No images, containers, volumes, source or trial evidence removed.",
    }
    with (REPORT / "owned-build-cache-reclamation.json").open("x") as stream:
        json.dump(value, stream, indent=2)


if __name__ == "__main__":
    main()
