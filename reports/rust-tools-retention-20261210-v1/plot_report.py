"""Render the terminal receipt: uv run --no-project --with matplotlib==3.10.8 python THIS_FILE."""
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
                           'svg.hashsalt': 'retention-20261210-v1', 'svg.fonttype': 'none'})
fig, axes = plt.subplots(1, 3, figsize=(14, 4.7), gridspec_kw={'width_ratios': [1, 1.7, 1.4]})
colors = ['#d59a45', '#277c91']
labels = ['Native', 'Rust']
for axis in axes:
    axis.spines[['top', 'right', 'left']].set_visible(False)
    axis.set_yticks([0, 1], labels)
    axis.invert_yaxis()
    axis.tick_params(axis='y', length=0)
    axis.grid(axis='x', color='#e5e7eb', linewidth=.7)
    axis.set_axisbelow(True)
axes[0].barh([0, 1], [row['graded_pass_stages'] for row in rows], color=colors, height=.5)
axes[0].set_xlim(0, 3.8)
axes[0].set_xticks([0, 1, 2, 3])
axes[0].set_title('Sealed stages passed')
for index, value in enumerate([2, 3]):
    axes[0].text(value + .08, index, f'{value}/3', va='center')
token_values = [row['known_observed_tokens_lower_bound'] for row in rows]
bars = axes[1].barh([0, 1], token_values, color=colors, height=.5)
bars[0].set_hatch('///')
axes[1].set_xlim(0, 990000)
axes[1].set_title('Observed normalized tokens')
axes[1].xaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value / 1000:g}k'))
axes[1].axvline(750000, color='#8a4c26', linestyle=':', linewidth=1.2)
axes[1].text(.98, .98, '750k threshold (dotted)', transform=axes[1].transAxes,
             ha='right', va='top', color='#704521', fontsize=8)
for index, value in enumerate(token_values):
    prefix = '≥ ' if index == 0 else ''
    axes[1].text(value + 12000, index, prefix + f'{value:,}', va='center', fontsize=10)
times = [row['full_workflow_seconds'] for row in rows]
axes[2].barh([0, 1], times, color=colors, height=.5)
axes[2].set_xlim(0, 850)
axes[2].set_title('Full workflow seconds')
for index, value in enumerate(times):
    axes[2].text(value + 12, index, f'{value:.3f}', va='center', fontsize=10)
fig.suptitle('One diagnostic pair. Rust completed 3/3; native reached the token threshold.',
             x=.07, ha='left', fontsize=14, fontweight='bold')
fig.text(.07, .065, 'Primary complete-episode client time: Rust 591.808 s; native unavailable after interruption.\n'
         'Secondary full workflow includes startup/auth, all work, capture, grading and cleanup. Network setup/cleanup is separate.\n'
         'Native tokens are a lower bound with one aborted request. No complete-episode efficacy ratio or 2× claim.',
         ha='left', fontsize=10, color='#374151', linespacing=1.5)
fig.subplots_adjust(left=.07, right=.985, top=.79, bottom=.31, wspace=.34)
fig.savefig(OUT / 'chart.svg', metadata={'Date': None})
fig.savefig(OUT / 'chart.png', dpi=150)
plt.close(fig)
