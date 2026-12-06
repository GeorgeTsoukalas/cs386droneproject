"""Run four isolated replicas, route bounded-delay messages and record observations."""
import argparse
from collections import defaultdict
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import random
import socket
import time

from .clock import CLOCK_MESSAGES
from .flight import CrazySim, Model
from .protocol import DRONES, POINTS, RADIUS, TICK_SECONDS, agent, station


class Audit:
    def __init__(self):
        self.crashes = {}
        self.suspicions = defaultdict(dict)
        self.removed = defaultdict(dict)
        self.last = {}
        self.by_slot = defaultdict(dict)
        self.evidence = set()
        self.invalid = set()
        self.false_suspicions = set()
        self.last_epoch = 0
        self.delivery_ticks = []
        self.wall = {}

    def observe(self, tick, drone, kind, data, batch_ticks):
        if kind == 'inspect':
            task, _, xyz = data
            if math.dist(xyz, station(task, drone)) <= RADIUS:
                self.evidence.add((task, drone))
        elif kind in ('suspect', 'absent'):
            self.suspicions[data].setdefault(drone, tick)
            if data not in self.crashes:
                self.false_suspicions.add((drone, data))
        elif kind == 'commit':
            slot, chain, plan, ordered = data
            self.by_slot[slot][drone] = chain
            epoch, members, owners, done = plan
            self.last[drone] = plan
            if drone == min(members) and ordered:
                self.delivery_ticks.append(tick - slot * batch_ticks)
            for task, owner in done:
                if (task, owner) not in self.evidence:
                    self.invalid.add(('unwitnessed', task, owner))
            for task, owner in enumerate(owners):
                if task not in dict(done) and owner not in members:
                    self.invalid.add(('orphan', slot, task))
            for failed in self.crashes:
                if failed not in members:
                    self.removed[failed].setdefault(drone, tick)

    def summary(self, tick, alive, finished, settings):
        conflicts = sum(len(set(v.values())) != 1 for v in self.by_slot.values())
        missed = sum(any(drone not in entries for drone in alive) for entries in self.by_slot.values())
        if settings['mode'] == 'distributed':
            expected = tick // (settings['delay'] * (settings['faults'] + 1))
            missed += len(set(range(expected)) - self.by_slot.keys())
        final = [self.last.get(i) for i in alive]
        agreed = bool(final) and all(p == final[0] for p in final) and final[0] is not None
        coverage = min((len(p[3]) if p else 0 for p in final), default=0)
        reconfigured = agreed and set(final[0][1]) == set(alive)
        failures = {}
        for drone, crash in self.crashes.items():
            detections = self.suspicions[drone]
            views = self.removed[drone]
            first = min(detections.values()) if detections else None
            last = max(views[d] for d in alive) if all(d in views for d in alive) else None
            failures[drone] = dict(crash_tick=crash,
                                   detection_ticks=None if first is None else first - crash,
                                   reconfiguration_ticks=None if last is None or first is None else last - first,
                                   recovery_ticks=None if last is None else last - crash)
            if settings['backend'] == 'crazysim':
                for key, start, end in [('detection', crash, first), ('reconfiguration', first, last),
                                        ('recovery', crash, last)]:
                    failures[drone][key + '_wall_s'] = (
                        round(self.wall[end] - self.wall[start], 4) if None not in (start, end) else None)
        consistent = agreed and not (conflicts or missed or self.invalid or self.false_suspicions)
        return dict(**settings, ticks=tick, tick_seconds=TICK_SECONDS, inspected=coverage,
                    total=len(POINTS), survivors=alive, conflicts=conflicts, missing_deliveries=missed,
                    invalid_assignments=sorted(self.invalid), false_suspicions=sorted(self.false_suspicions),
                    consistent=consistent, complete=bool(finished and consistent and reconfigured
                                                         and coverage == len(POINTS)),
                    failures=failures, broadcast_ticks=max(self.delivery_ticks, default=None),
                    final_plan=final[0] if agreed else None)


def run(*, backend='model', mode='distributed', crashes=(), faults=1, delay=2, seed=1,
        limit=800, trace=None, verbose=False, clock_sync=False, membership="heartbeat"):
    if backend not in ('model', 'crazysim') or mode not in ('distributed', 'central'):
        raise ValueError('Unknown backend or protocol')
    if membership not in ('heartbeat', 'ring') or (membership == 'ring' and mode != 'distributed'):
        raise ValueError('Ring membership requires the distributed atomic broadcast mode')
    if faults not in (1, 2, 3) or not 1 <= delay <= 20 or limit < 1:
        raise ValueError('Use 1–3 faults, a 1–20 tick link bound, and a positive tick limit')
    if len(crashes) > faults or len({d for d, t, k in crashes}) != len(crashes):
        raise ValueError('Each crash must affect a different agent within the fault budget')
    for d, t, k in crashes:
        if d not in DRONES or not 0 <= t <= limit or not 0 <= k <= 3:
            raise ValueError('Crash syntax is DRONE:TICK:PEERS, with 0–3 peers')
    schedule = {(d, t): k for d, t, k in crashes}
    batch_ticks = delay * (faults + 1 if mode == 'distributed' else 2)
    rng = random.Random(seed)
    clock_rng = random.Random(seed) if clock_sync else None
    ctx = mp.get_context('spawn')
    processes, pipes, plants = {}, {}, {}
    alive = list(DRONES)
    pending = defaultdict(lambda: defaultdict(list))
    audit = Audit()
    out = open(trace, 'x') if trace else None
    display = None
    if backend == 'crazysim' and os.environ.get('SIMULATOR_HEADLESS', '0') != '1':
        display = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        display.setblocking(False)
    started = time.monotonic()
    tick = 0

    def record(tick, drone, kind, value):
        if out:
            out.write(json.dumps(dict(tick=tick, wall_s=round(time.monotonic()-started, 4),
                                      drone=drone, event=kind, value=value)) + '\n')
        if verbose and kind in ('crash', 'suspect', 'absent', 'inspect'):
            print(f'{tick:4d}  D{drone}  {kind:8s}  {value}', flush=True)

    def crash(drone, tick):
        if len(audit.crashes) >= faults:
            raise RuntimeError('Observed more controller crashes than the configured bound')
        process = processes[drone]
        if process.is_alive():
            process.kill()
        process.join(3)
        alive.remove(drone)
        audit.crashes[drone] = tick
        plants[drone].land()
        record(tick, drone, 'crash', process.exitcode)

    try:
        if backend == 'crazysim':
            import cflib.crtp
            cflib.crtp.init_drivers()
        for d in DRONES:
            parent, child = ctx.Pipe()
            p = ctx.Process(target=agent, args=(child, d, delay, faults, mode, clock_sync, membership),
                            name=f'replica-D{d}')
            p.start()
            child.close()
            processes[d], pipes[d] = p, parent
            plants[d] = CrazySim(d) if backend == 'crazysim' else Model(d)
        deadline = time.monotonic() + 90
        while any(plant.sample() is None for plant in plants.values()):
            if time.monotonic() >= deadline:
                raise TimeoutError('Four pose streams required; start a fresh four-drone simulator')
            time.sleep(0.05)
        started = time.monotonic()
        finished = False
        for tick in range(limit + 1):
            if backend == 'crazysim':
                time.sleep(max(0, started + tick * TICK_SECONDS - time.monotonic()))
            audit.wall[tick] = time.monotonic() - started
            inbox = pending.pop(tick, {})
            for d in alive.copy():
                try:
                    sample = plants[d].sample()
                    record(tick, d, 'pose', sample)
                    pipes[d].send((tick, inbox.get(d, ()), sample))
                except (BrokenPipeError, EOFError, ConnectionResetError):
                    crash(d, tick)
            complete = {}
            for d in alive.copy():
                if not pipes[d].poll(10):
                    raise TimeoutError(f'D{d} missed the harness barrier at tick {tick}')
                try:
                    slot, packets, events, task, complete[d] = pipes[d].recv()
                except (EOFError, ConnectionResetError):
                    crash(d, tick)
                    continue
                for kind, data in events:
                    audit.observe(tick, d, kind, data, batch_ticks)
                    record(tick, d, kind, data)
                    if kind == 'commit' and display is not None and d == min(alive):
                        # This copy is for presentation only. A slow viewer may skip updates.
                        try:
                            display.sendto(json.dumps((POINTS, data[2])).encode(), ('127.0.0.1', 20851))
                        except BlockingIOError:
                            pass
                    if verbose and kind == 'commit' and data[2][0] > audit.last_epoch:
                        audit.last_epoch = data[2][0]
                        print(f'{tick:4d}  view {audit.last_epoch}  members {data[2][1]}  owners {data[2][2]}', flush=True)
                peers = [other for other in DRONES if other != d]
                rng.shuffle(peers)
                cut = schedule.get((d, tick))
                for kind, recipients, payload in packets:
                    link_rng = clock_rng if kind in CLOCK_MESSAGES else rng
                    for peer in peers if cut is None else peers[:cut]:
                        if peer in recipients and peer in alive:
                            arrival = tick + link_rng.randint(1, delay)
                            pending[arrival][peer].append((kind, d, slot, payload))
                            if cut is not None:
                                record(tick, d, 'partial_send', (kind, peer, slot, payload))
                if cut is not None:
                    crash(d, tick)
                else:
                    plants[d].command(task)
            # Allow a late crash to be reflected in the membership before ending.
            if (all(complete.get(d) for d in alive) and len(audit.crashes) >= len(crashes)
                    and all(d in audit.last and list(audit.last[d][1]) == alive for d in alive)):
                finished = True
                break
        settings = dict(backend=backend, mode=mode, seed=seed, delay=delay, faults=faults,
                        membership=membership)
        result = audit.summary(tick, alive, finished, settings)
        result['mission_wall_s'] = round(time.monotonic() - started, 3)
        return result
    finally:
        try:
            for plant in plants.values():
                plant.land()
            if backend == 'crazysim' and any(p.airborne for p in plants.values()):
                deadline = time.monotonic() + 15
                while any(p.airborne and p.sample()[1][2] > 0.055 for p in plants.values()):
                    if time.monotonic() > deadline:
                        raise TimeoutError('Landing did not reach the ground telemetry threshold')
                    time.sleep(0.1)
            for d, plant in plants.items():
                record(tick, d, 'ground', plant.sample())
        finally:
            for d, p in processes.items():
                if p.is_alive():
                    try:
                        pipes[d].send(None)
                    except (EOFError, BrokenPipeError, ConnectionResetError):
                        pass
                p.join(2)
                if p.is_alive():
                    p.kill()
                    p.join()
                pipes[d].close()
            for plant in plants.values():
                plant.close()
            if display is not None:
                display.close()
            if out:
                out.close()


def crash_spec(value):
    try:
        values = tuple(map(int, value.split(':')))
        if len(values) == 2:
            return (*values, 0)
        if len(values) == 3:
            return values
    except ValueError:
        pass
    raise argparse.ArgumentTypeError('Expected DRONE:TICK[:PEERS]')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--backend', choices=['model', 'crazysim'], default='model')
    ap.add_argument('--mode', choices=['distributed', 'central'], default='distributed')
    ap.add_argument('--clock-sync', action='store_true',
                    help='run the lecture clock synchronization service alongside the mission')
    ap.add_argument('--membership', choices=['heartbeat', 'ring'], default='heartbeat')
    ap.add_argument('--crash', type=crash_spec, action='append', default=[])
    ap.add_argument('--faults', type=int, default=1)
    ap.add_argument('--delay', type=int, default=2, help='maximum one-way delay in ticks')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--limit', type=int, default=1200)
    ap.add_argument('--trace', type=Path, help='create a new JSONL event log')
    ap.add_argument('--summary', type=Path, help='create a new JSON result file')
    args = ap.parse_args()
    if args.summary and args.summary.exists():
        ap.error('Choose a new summary filename')
    try:
        result = run(backend=args.backend, mode=args.mode, crashes=args.crash, faults=args.faults,
                     delay=args.delay, seed=args.seed, limit=args.limit, trace=args.trace,
                     verbose=True, clock_sync=args.clock_sync, membership=args.membership)
    except ValueError as exc:
        ap.error(str(exc))
    encoded = json.dumps(result, indent=2)
    if args.summary:
        with args.summary.open('x') as out:
            print(encoded, file=out)
    print(encoded)
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
