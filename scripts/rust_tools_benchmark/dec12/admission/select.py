"""Prospective development selection; reads task metadata, never model outcomes."""
import datetime
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "reports/rust-tools-2x-dec12/admission"
SOURCE = ROOT / "reports/rust-tools-development-20261209/protocol-real-v7.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_once(path, value):
    if path.exists():
        assert json.loads(path.read_text()) == value, f"Refusing to replace commitment: {path}"
    else:
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    source = json.loads(SOURCE.read_text())
    pool = sorted((t for t in source["tasks"] if t.get("kind") == "repository"
                   and t.get("family") in ("navigation", "behavior-change")), key=lambda t: t["id"])
    assert len(pool) == 4 and len({t["id"] for t in pool}) == 4
    navigation = min((t for t in pool if t["family"] == "navigation"), key=lambda t: t["id"])
    edit = min((t for t in pool if t["family"] == "behavior-change" and t["repository"] != navigation["repository"]),
               key=lambda t: t["id"])
    catalog = {"schema": "cami-dec12-development-selection/1", "scope": "development; not holdout",
               "tasks": [navigation, edit]}
    catalog_path = OUT / "task-catalog.json"
    save_once(catalog_path, catalog)
    selection_path = OUT / "selection.json"
    existing = json.loads(selection_path.read_text()) if selection_path.exists() else {}
    selection = {
        "schema": "cami-dec12-prospective-selection/1",
        "created_at": existing.get("created_at", datetime.datetime.now(datetime.timezone.utc).isoformat()),
        "scope": "Development only; reused previously admitted cases, not a new held-out population.",
        "source_catalog": str(SOURCE.relative_to(ROOT)), "source_catalog_sha256": sha(SOURCE),
        "selection_script_sha256": sha(Path(__file__)),
        "pool": [{key: t[key] for key in ("id", "family", "repository", "base_commit")} for t in pool],
        "rule": "From the four admitted real repository cases in protocol-real-v7: lexicographically minimum navigation id; then lexicographically minimum behavior-change id from a different repository. No timing, usage, model outcomes, task loss, or product feature match enters selection.",
        "selected_ids": [navigation["id"], edit["id"]],
        "catalog_path": str(catalog_path.relative_to(ROOT)), "catalog_sha256": sha(catalog_path),
        "readiness": "Selection fixed; independently verify admission before live protocol freeze.",
        "real_model_calls": 0,
    }
    save_once(selection_path, selection)
    print(json.dumps({"selected_ids": selection["selected_ids"], "catalog_path": selection["catalog_path"],
                      "selection_sha256": sha(selection_path), "catalog_sha256": sha(catalog_path)}, indent=2))


if __name__ == "__main__":
    main()
