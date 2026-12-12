"""Recompute report statistics and draw its figure from bundled evidence."""
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
E = HERE / 'evidence'
load = lambda name: json.loads((E / name).read_text())
d = load('diverse-receipt.json')
c = load('cachetools-receipt.json')
r = load('requests-receipt.json')
rows = d['pairs']
assert len(rows) == 10 and len(d['attempts']) == 20
for row in rows:
    assert abs(row['rust_seconds'] / row['native_seconds'] - row['time_ratio']) < 1e-12
    assert abs(row['rust_tokens'] / row['native_tokens'] - row['token_ratio']) < 1e-12
for attempt in d['attempts']:
    assert sum(attempt['token_components'].values()) == attempt['tokens']
assert sum(x['tokens'] for x in d['attempts']) == 2346325
assert sum(x['semantic_quality'] for x in d['attempts']) == 20
assert sum(x['original_wrapper_quality'] for x in d['attempts']) == 18
assert len(c['rows']) == 10
stats = {'diverse': {}, 'cachetools': {}, 'requests': {}}
for key in ['time_ratio', 'token_ratio']:
    values = [x[key] for x in rows]
    omitted = [x[key] for x in rows if x['repository'] != 'sortedcontainers']
    stats['diverse'][key] = {'median': median(values), 'reduction_percent': 100*(1-median(values)), 'rust_wins': sum(x < 1 for x in values), 'without_sortedcontainers': median(omitted)}
    assert abs(median(values) - d['paired'][key]['median']) < 1e-12
for key in ['full_seconds','observed_tokens']:
    n = [x[key] for x in c['rows'] if x['arm'] == 'native']
    u = [x[key] for x in c['rows'] if x['arm'] == 'rust']
    wins = sum(next(x[key] for x in c['rows'] if x['arm']=='rust' and x['repetition']==i) < next(x[key] for x in c['rows'] if x['arm']=='native' and x['repetition']==i) for i in range(1,6))
    stats['cachetools'][key] = {'native_median': median(n), 'rust_median': median(u), 'reduction_percent': 100*(1-median(u)/median(n)), 'rust_wins': wins}
    assert wins == 4
native, rust = ({x['arm']:x for x in r['arms']}[key] for key in ['native','rust'])
for key in ['full_arm_with_network_seconds','observed_tokens']:
    computed=100*(1-rust[key]/native[key])
    assert abs(computed-r['rust_reduction_percent'][key])<1e-10
    stats['requests'][key]={'native':native[key],'rust':rust[key],'reduction_percent':computed}
for row in c['rows']:
    assert sum(row['token_components'].values()) == row['observed_tokens']
click = list(csv.DictReader((E/'click-timings.tsv').open(), delimiter='\t'))
stats['click'] = {method: median(float(x['wall_ms']) for x in click if x['method']==method and x['phase']=='whole') for method in ['file','symbol','full']}
assert sum(next(float(x['wall_ms']) for x in click if x['round']==str(i) and x['method']=='symbol' and x['phase']=='whole') > next(float(x['wall_ms']) for x in click if x['round']==str(i) and x['method']=='file' and x['phase']=='whole') for i in range(1,10)) == 9
stats['verification'] = 'Bundled numeric receipts recomputed; no new model or timing runs.'
(E/'verification.json').write_text(json.dumps(stats, indent=2)+'\n')
order = ['mi-split-empty','mi-interleave-fill','boltons-path-snapshot','boltons-slug-limit','sorted-count-range','sorted-rename-key','ordered-pop-index','ordered-move-end','pathspec-tree-subdir','pathspec-copy']
rows = sorted(rows, key=lambda x: order.index(x['task']))
with (E/'paired-task-results.csv').open('w',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');writer.writeheader();writer.writerows(rows)
plt.rcParams.update({'font.family':'serif','font.serif':['Liberation Serif','DejaVu Serif'],'font.size':9,'pdf.fonttype':42})
fig, axes = plt.subplots(1,2,figsize=(6.3,2.13),sharey=True,gridspec_kw={'wspace':0.16})
for ax, key, title in zip(axes,['time_ratio','token_ratio'],['Full workflow time','Observed tokens']):
    ax.axvline(1,color='#555555',linewidth=0.8,linestyle='--',zorder=1)
    for i, row in enumerate(rows):
        value = row[key]
        ax.plot([1,value],[i,i],color='#949494',linewidth=1,zorder=2)
        ax.scatter(value,i,c='#183e61' if value<1 else '#923d32',s=20,zorder=3)
    ax.set_xlim(0.39,1.48)
    ax.set_xticks([0.5,0.75,1,1.25,1.5],['0.50','0.75','1.00','1.25','1.50'])
    ax.set_xlim(0.39,1.56)
    ax.set_title(title,fontsize=10)
    ax.set_xlabel('Rust / native',fontsize=9)
    ax.grid(axis='y',color='#eeeeee',linewidth=0.6)
    ax.tick_params(length=0)
    for s in ax.spines.values():s.set_visible(False)
axes[0].set_yticks(range(10),order,fontsize=8)
axes[0].invert_yaxis()
fig.subplots_adjust(left=0.29,right=0.97,bottom=0.19,top=0.89)
fig.savefig(HERE/'figures/paired-ratios.pdf')
fig.savefig(HERE/'figures/paired-ratios.png',dpi=220)
print(json.dumps(stats,indent=2))
