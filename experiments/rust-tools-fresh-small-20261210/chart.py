"""Render every repeat and the median; never select a best attempt."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'reports/rust-tools-fresh-small-20261210'
data = json.loads((OUT / 'receipt.json').read_text())
sections = []
for field, title, unit in [('full_seconds', 'Полное время', 'с'), ('observed_tokens', 'Токены, включая кэш', '')]:
    values = [row[field] for row in data['rows'] if row.get(field) is not None]
    maximum = max(values) * 1.08
    rows = []
    for arm, label, color in [('native', 'OpenCode', 'var(--chart-1)'), ('rust', 'Rust-интеграция', 'var(--chart-2)')]:
        summary = data['summaries'][field][arm]
        points = [row[field] for row in data['rows'] if row['arm'] == arm and row.get(field) is not None]
        median = summary['median']
        low, high = summary['min'], summary['max']
        dots = ''.join(f'<span class="dot" style="left:{v / maximum * 100:.3f}%;top:{10 + (i % 3) * 7}px" title="Повтор {i+1}: {v:.1f}"></span>' for i, v in enumerate(points))
        number = f'{median:,.0f}'.replace(',', ' ') if field == 'observed_tokens' else f'{median:.1f}'
        rows.append(f'<div class="row" style="--series:{color}"><div class="label"><strong>{label}</strong><span>медиана {number} {unit}</span></div><div class="track"><span class="range" style="left:{low/maximum*100:.3f}%;width:{(high-low)/maximum*100:.3f}%"></span>{dots}<span class="median" style="left:{median/maximum*100:.3f}%" title="Медиана"></span></div></div>')
    sections.append(f'<section><h3>{title}</h3>{"".join(rows)}<div class="axis"><span>0</span><span>{maximum:,.0f} {unit}</span></div></section>')
html = '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{margin:0;color:var(--foreground);font-family:var(--font-sans)}section{margin:16px 0 24px}h3{font-size:17px;margin:0 0 14px}.row{height:66px}.label{display:flex;justify-content:space-between;gap:8px;font-size:13px}.label span{color:var(--muted-foreground)}.track{height:35px;position:relative;border-bottom:1px solid var(--border)}.range{position:absolute;height:4px;top:17px;background:var(--series);opacity:.4}.dot{position:absolute;width:8px;height:8px;border-radius:50%;background:var(--series);transform:translateX(-50%)}.median{position:absolute;top:14px;width:10px;height:10px;background:var(--series);transform:translateX(-50%) rotate(45deg);border:1px solid var(--foreground)}.axis{display:flex;justify-content:space-between;font-size:11px;color:var(--muted-foreground)}p{font-size:13px;color:var(--muted-foreground);line-height:1.45}
</style></head><body><p>Две новые задачи в cachetools · пять повторов на вариант.<br>Точки — отдельные запуски, полоса — диапазон, ромб — медиана. Меньше — лучше.</p>''' + ''.join(sections) + '<p>Один репозиторий; продукт заморожен до написания задач. Автосжатие OpenCode включено у обеих сторон.</p></body></html>'
(OUT / 'chart.html').write_text(html)
print(OUT / 'chart.html')
