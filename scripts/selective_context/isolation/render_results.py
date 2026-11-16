"""Render sealed final and separate warm measurements without changing estimators."""

import html
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/selective-context-20261115/isolated"


def load(path):
    return json.loads(path.read_text())


def main():
    final = load(REPORT / "final/results.json")
    protocol = load(REPORT / "final/protocol.json")
    warm = load(REPORT / "warm/results.json")
    development = load(REPORT / "development-v2/results.json")
    assert (
        final["status"] == "completed" and warm["complete"] and development["status"] == "completed"
    )
    candidate = protocol["candidate"]
    destination = REPORT / "figures"
    destination.mkdir(exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11})
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5), layout="constrained")
    metrics = [("seconds", "Full task time"), ("tokens", "All observed tokens")]
    cold_values = []
    for ax, (metric, title) in zip(axes, metrics):
        value = final["aggregate"][candidate][metric]
        if value is not None:
            estimate = value["median_task_ratio"]
            low, high = value["task_cluster_bootstrap_95"]
            ax.barh([1, 0], [1, estimate], color=["#8a98a7", "#2d729f"], height=0.5)
            ax.errorbar(
                estimate,
                0,
                xerr=[[max(0, estimate - low)], [max(0, high - estimate)]],
                fmt="none",
                color="#182d40",
                capsize=5,
            )
            ax.text(estimate + 0.025, 0, f"{estimate:.3f}", va="center")
            cold_values.append((title, estimate, low, high))
            ax.set_xlim(0, max(1.2, high + 0.2))
        else:
            ax.text(
                0.5, 0.5, "Incomplete usage: no ratio estimate", ha="center", transform=ax.transAxes
            )
        ax.axvline(0.5, color="#bc4b51", linestyle="--", linewidth=1.5, label="50% target")
        ax.set_yticks([1, 0], ["Plain", candidate])
        ax.set_title(title)
        ax.set_xlabel("Ratio to plain; lower is better")
        ax.spines[["right", "top"]].set_visible(False)
    fig.suptitle(
        "30 heldout tasks × 5 fresh runs per arm\nMedian task ratio; task-cluster bootstrap 95% interval"
    )
    for suffix in ["png", "svg", "pdf"]:
        fig.savefig(destination / f"cold-final.{suffix}", dpi=170)
    plt.close(fig)
    arms = ["initial", "working-set", "incremental"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5), layout="constrained")
    for ax, (metric, title) in zip(axes, metrics):
        values = [warm["summary"][arm]["ratios_to_plain"][metric] for arm in arms]
        if all(v is not None for v in values):
            ax.barh(range(3), values, color=["#9aa6b2", "#2d729f", "#368873"], height=0.55)
            for i, v in enumerate(values):
                ax.text(v + 0.025, i, f"{v:.3f}", va="center")
            ax.set_xlim(0, max(1.2, max(values) + 0.2))
        else:
            ax.text(
                0.5,
                0.5,
                "Incomplete usage: no complete ratios",
                ha="center",
                transform=ax.transAxes,
            )
        ax.axvline(1, color="#647485", linewidth=1)
        ax.axvline(0.5, color="#bc4b51", linestyle="--", linewidth=1.5)
        ax.set_yticks(range(3), arms)
        ax.set_title(title)
        ax.set_xlabel("Mean full sequence cost / plain")
        ax.spines[["right", "top"]].set_visible(False)
    fig.suptitle(
        "Separate warm study: one authored three-turn sequence\n5 fresh sessions per arm; startup and all turns included"
    )
    for suffix in ["png", "svg", "pdf"]:
        fig.savefig(destination / f"warm-sequence.{suffix}", dpi=170)
    plt.close(fig)
    data = {
        "candidate": candidate,
        "cold": cold_values,
        "warm": {arm: warm["summary"][arm]["ratios_to_plain"] for arm in arms},
        "target_50_achieved": final["target_50_achieved"],
    }
    (destination / "chart-data.json").write_text(json.dumps(data, indent=2) + "\n")
    cells = "".join(
        f"<tr><td>{html.escape(title)}</td><td>{value:.3f}</td><td>{lo:.3f}–{hi:.3f}</td></tr>"
        for title, value, lo, hi in cold_values
    )
    # Inline SVG uses theme colors so the same artifact is readable in T3.
    max_ratio = max([1.2] + [row[3] + 0.12 for row in cold_values])
    rows = []
    for i, (title, value, lo, hi) in enumerate(cold_values):
        y = 38 + i * 82
        scale = 480 / max_ratio
        rows.append(
            f'<text x="0" y="{y - 12}" fill="var(--foreground)">{html.escape(title)}</text><rect x="0" y="{y}" width="{value * scale:.1f}" height="24" rx="3" fill="var(--chart-1)"/><line x1="{lo * scale:.1f}" x2="{hi * scale:.1f}" y1="{y + 12}" y2="{y + 12}" stroke="var(--foreground)" stroke-width="2"/><text x="{hi * scale + 8:.1f}" y="{y + 17}" fill="var(--foreground)">{value:.3f}</text>'
        )
    visual = "".join(rows)
    warm_rows = "".join(
        f"<tr><td>{html.escape(arm)}</td><td>{warm['summary'][arm]['ratios_to_plain']['seconds']:.3f}</td>"
        f"<td>{warm['summary'][arm]['ratios_to_plain']['tokens']:.3f}</td></tr>"
        for arm in arms
    )
    document = f'''<!doctype html><html><head><meta charset="utf-8"><style>body{{font-family:var(--font-sans,system-ui);color:var(--foreground)}}p{{line-height:1.45}}svg{{width:100%;height:205px}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:8px 4px;text-align:left;border-bottom:1px solid var(--border)}}small{{color:var(--muted-foreground)}}.status{{font-weight:600}}</style></head><body><p class="status">CAMI · 30 новых задач, по 5 запусков каждого варианта</p><svg viewBox="0 0 620 205" role="img" aria-label="Отношение полного времени и всех токенов к обычному агенту">{visual}<line x1="{0.5 * 480 / max_ratio:.1f}" x2="{0.5 * 480 / max_ratio:.1f}" y1="18" y2="177" stroke="var(--destructive)" stroke-dasharray="4 4"/><text x="{0.5 * 480 / max_ratio + 5:.1f}" y="198" fill="var(--muted-foreground)">цель 0,5</text><line x1="{480 / max_ratio:.1f}" x2="{480 / max_ratio:.1f}" y1="18" y2="177" stroke="var(--border)"/><text x="{480 / max_ratio + 5:.1f}" y="198" fill="var(--muted-foreground)">обычный агент 1,0</text></svg><table><tr><th>Метрика</th><th>Отношение</th><th>95% интервал</th></tr>{cells}</table><p><small>Кандидат: {html.escape(candidate)}. Медиана отношений по задачам; bootstrap по задачам. Все наблюдаемые токены включают cache read. Последовательная работа оценена отдельно. Цель 50%: {"подтверждена по установленным правилам" if final["target_50_achieved"] else "не подтверждена"}.</small></p></body></html>'''
    document = document.replace(
        "</body>",
        "<p><small>Качество: база 115/150; кандидат 114/150 по строгому правилу, "
        "115/150 модельных решений. Полный операционный критерий не пройден. "
        "Исходный сбой и 1089,7 с перерыва на исправление сохранены.</small></p>"
        "<p>Отдельно: одна последовательность из трёх зависимых задач</p>"
        "<table><tr><th>Вариант</th><th>Время / база</th><th>Токены / база</th></tr>"
        + warm_rows
        + "</table><p><small>По 5 свежих сессий; качество 20/20 сессий (60/60 этапов). "
        "Это один авторский сюжет, без обобщения на независимые задачи.</small></p></body>",
    )
    (destination / "inline.html").write_text(document)
    print(json.dumps(data))


if __name__ == "__main__":
    main()
