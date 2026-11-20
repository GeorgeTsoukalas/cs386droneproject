"""Plot the model trials. Usage: python evaluation/plot.py [trial.csv] [figure.png]"""
import csv
from pathlib import Path
from statistics import median
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

root = Path(__file__).parent
with open(sys.argv[1] if len(sys.argv) > 1 else root / 'model-trials.csv') as f:
    rows = list(csv.DictReader(f))
fig, (ax, bx) = plt.subplots(1, 2, figsize=(10, 4.1), layout='constrained')
delays = [1, 2, 4]
for key, label, color in [('detection_ticks', 'First suspicion', '#245c8c'),
                          ('recovery_ticks', 'All survivors reconfigured', '#ad522c')]:
    values = [[int(r[key]) * 100 for r in rows if r['scenario'] == 'partial D2'
               and int(r['delay_ticks']) == delay] for delay in delays]
    centers = [median(v) for v in values]
    ax.errorbar([d * 100 for d in delays], centers,
                yerr=[[c - min(v) for c, v in zip(centers, values)],
                      [max(v) - c for c, v in zip(centers, values)]],
                marker='o', capsize=4, label=label, color=color)
ax.set(title='D2 crashes during broadcast', xlabel='Maximum one-way delay (model ms)',
       ylabel='Time since crash (model ms)', xticks=[100, 200, 400], ylim=(0, 2200))
ax.legend(frameon=False)
scenarios = ['healthy', 'early D2', 'partial D2', 'late D2', 'leader D1', 'two crashes', 'three crashes']
times = [[int(r['ticks']) / 10 for r in rows if r['scenario'] == s and r['mode'] == 'distributed']
         for s in scenarios]
for i, v in enumerate(times):
    bx.plot([min(v), max(v)], [i, i], color='#739a93', linewidth=3)
    bx.scatter(median(v), i, color='#19564c', s=32, zorder=3)
bx.set(title='Time to finish 12 inspections', xlabel='Model seconds (median and range)',
       yticks=range(len(scenarios)), yticklabels=scenarios)
bx.invert_yaxis()
for a in (ax, bx):
    a.spines[['top', 'right']].set_visible(False)
    a.grid(axis='x', alpha=0.18)
fig.savefig(sys.argv[2] if len(sys.argv) > 2 else root / 'model-results.png', dpi=160)
