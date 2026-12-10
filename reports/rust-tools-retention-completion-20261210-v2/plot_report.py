"""Render the single fresh pair; no model calls."""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

OUT = Path(__file__).resolve().parent
receipt = json.loads((OUT / 'receipt.json').read_text())
rows = receipt['arms']
matplotlib.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 11,
                           'svg.hashsalt': 'retention-completion-20261210-v2', 'svg.fonttype': 'none'})
fig, axes = plt.subplots(1, 3, figsize=(14, 4.8), gridspec_kw={'width_ratios': [1, 1.5, 1.6]})
colors = ['#d59a45', '#277c91']
metrics = [('Stages passed', 'graded_pass_stages'),
           ('Full workflow + network (seconds)', 'full_arm_with_network_seconds'),
           ('Observed tokens incl. cache + reasoning', 'known_observed_tokens_lower_bound')]
for axis, (title, key) in zip(axes, metrics):
    values = [row[key] for row in rows]
    axis.spines[['top', 'right', 'left']].set_visible(False)
    axis.set_yticks([0, 1], ['Native', 'Rust'])
    axis.invert_yaxis()
    axis.tick_params(axis='y', length=0)
    axis.grid(axis='x', color='#e5e7eb', linewidth=.7)
    axis.set_axisbelow(True)
    bars = axis.barh([0, 1], values, color=colors, height=.5)
    maximum = max(values)
    axis.set_xlim(0, maximum * 1.36)
    axis.set_title(title, fontsize=11)
    for index, value in enumerate(values):
        if key == 'graded_pass_stages':
            label = f'{value}/3'
        elif key == 'full_arm_with_network_seconds':
            label = f'{value:.3f}'
        else:
            label = f'{value:,}'
            if not rows[index]['usage_complete']:
                label = '≥ ' + label
                bars[index].set_hatch('///')
        axis.text(value + maximum * .025, index, label, va='center', fontsize=10)
    if key == 'known_observed_tokens_lower_bound':
        axis.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value/1000:g}k'))
    elif key == 'graded_pass_stages':
        axis.set_xticks([0, 1, 2, 3])
if receipt['complete_equal_quality_pair']:
    ratios = receipt['native_over_rust_ratios']
    heading = (f"One fresh pair: Native/Rust {ratios['full_arm_with_network_seconds']:.2f}× time, "
               f"{ratios['observed_tokens']:.2f}× observed tokens. Both passed 3/3.")
else:
    heading = 'One fresh diagnostic pair; incomplete equal-quality comparison. Ratios unavailable.'
fig.suptitle(heading, x=.065, ha='left', fontsize=14, fontweight='bold')
fig.text(.065, .065,
         'Full workflow includes source/setup, model/tools, all turns, capture, canonical grading, cleanup and network.\n'
         'Observed tokens = input + output + reasoning + cache.read + cache.write; one count per assistant ID.\n'
         'One authored episode, fixed order. Descriptive only; no general 2× efficacy or tool-only token claim. Prior censored pair separate.',
         ha='left', fontsize=10, color='#374151', linespacing=1.5)
fig.subplots_adjust(left=.065, right=.985, top=.78, bottom=.32, wspace=.37)
fig.savefig(OUT / 'chart.svg', metadata={'Date': None})
fig.savefig(OUT / 'chart.png', dpi=150)
plt.close(fig)
