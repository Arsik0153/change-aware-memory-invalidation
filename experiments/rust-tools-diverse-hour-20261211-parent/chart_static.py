"""Static chart: all values and bars exist without script execution."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'reports/rust-tools-diverse-hour-20261211/parent-final'
data=json.loads((OUT/'receipt.json').read_text())
sections=[]
for key,title in [('time_ratio','Полное время'),('token_ratio','Токены, включая кэш')]:
    summary=data['paired'][key]
    scale=max(1.6,max(p[key] for p in data['pairs'])*1.06)
    rows=[]
    for p in data['pairs']:
        value=p[key]
        label=html.escape(p['task'])
        color='var(--chart-2)' if value<1 else 'var(--chart-3)'
        rows.append(f'<div class="row"><div class="label"><span>{label}</span><strong>{value:.3f}</strong></div><div class="track"><div class="bar" style="width:{100*value/scale:.3f}%;background:{color}"></div><span class="equal" style="left:{100/scale:.3f}%"></span></div></div>')
    sections.append(f'<section><h3>{title}</h3><p class="summary">Медиана: {summary["median"]:.3f} · Rust лучше в {summary["rust_wins"]}/10 задачах</p>{"".join(rows)}</section>')
page='''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{margin:0;color:var(--foreground);font-family:var(--font-sans)}p{font-size:13px;line-height:1.45;color:var(--muted-foreground)}section{margin:24px 0}h3{font-size:17px;margin:0 0 6px}.summary{margin:0 0 14px}.row{margin:9px 0}.label{display:flex;justify-content:space-between;gap:8px;font-size:12px;line-height:16px}.track{height:10px;position:relative;margin-top:3px;background:var(--secondary);border-radius:3px}.bar{height:10px;border-radius:3px}.equal{position:absolute;height:16px;top:-3px;border-left:1px dashed var(--foreground);opacity:.7}.note{border-left:3px solid var(--warning);padding-left:10px}
</style></head><body><p>10 задач · 5 Python-проектов · по одному запуску каждой версии.<br>Отношение Rust / OpenCode: <strong>меньше 1 — лучше</strong>. Пунктир — одинаковый результат.</p>'''+''.join(sections)+'''<p class="note">Ошибка учёта проверок исправлена после старта. Все 20 попыток сохранены; платных перезапусков нет. Это диагностический результат, не доказательство устойчивого превосходства.</p></body></html>'''
assert '<script' not in page and page.count('class="bar"')==20
(OUT/'chart-static.html').write_text(page)
print(OUT/'chart-static.html')
