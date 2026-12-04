"""Run the reproducible protocol experiment matrix and export one row per trial."""
import argparse
import csv
from pathlib import Path

from .mission import run

SCENARIOS = {
    'healthy': (1, []),
    'early D2': (1, [(2, 1, 0)]),
    'partial D2': (1, [(2, 12, 1)]),
    'late D2': (1, [(2, 35, 2)]),
    'leader D1': (1, [(1, 12, 0)]),
    'two crashes': (2, [(2, 12, 1), (3, 14, 1)]),
    'three crashes': (3, [(2, 12, 1), (3, 14, 1), (4, 16, 1)]),
}


def evaluate(filename, seeds, membership="heartbeat"):
    failed = []
    with filename.open('x', newline='') as out:
        writer = None
        for scenario, (faults, crashes) in SCENARIOS.items():
            modes = ('distributed',)
            if membership == 'heartbeat' and scenario in ('healthy', 'leader D1'):
                modes += ('central',)
            for mode in modes:
                for delay in (1, 2, 4):
                    for seed in range(1, seeds + 1):
                        r = run(mode=mode, crashes=crashes, faults=faults, delay=delay, seed=seed,
                                membership=membership)
                        failures = r['failures'].values()
                        row = dict(scenario=scenario, mode=mode, seed=seed, delay_ticks=delay,
                                   complete=r['complete'], ticks=r['ticks'], inspected=r['inspected'],
                                   consistent=r['consistent'], conflicts=r['conflicts'],
                                   missing_deliveries=r['missing_deliveries'],
                                   false_suspicions=len(r['false_suspicions']),
                                   atomic_delivery_ticks=r['broadcast_ticks'])
                        for key in ('detection_ticks', 'reconfiguration_ticks', 'recovery_ticks'):
                            row[key] = max((v[key] for v in failures if v[key] is not None), default=None)
                        if writer is None:
                            writer = csv.DictWriter(out, fieldnames=row, lineterminator='\n')
                            writer.writeheader()
                        writer.writerow(row)
                        expected = not (mode == 'central' and scenario == 'leader D1')
                        if r['complete'] != expected or not r['consistent']:
                            failed.append((scenario, mode, delay, seed))
    if failed:
        raise RuntimeError(f'Unexpected trial outcomes: {failed}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path)
    parser.add_argument('--seeds', type=int, default=5)
    parser.add_argument('--membership', choices=['heartbeat', 'ring'], default='heartbeat')
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error('Use at least one seed')
    evaluate(args.csv, args.seeds, args.membership)
