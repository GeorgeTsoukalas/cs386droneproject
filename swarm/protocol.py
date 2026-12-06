"""Replicated mission state and synchronous crash-stop atomic broadcast."""
import hashlib
import json
import math

from .clock import CLOCK_MESSAGES, ClockSync
from .membership import RingMembership

DRONES = (1, 2, 3, 4)
SPAWNS = ((0, 0), (1, 0), (0, 1), (1, 1))
# Each pass starts with one station per quadrant. All coordinates are world metres.
POINTS = tuple((x + dx, y + dy) for dx, dy in ((0.35, 0.25), (-0.3, 0.35), (0.2, -0.35))
               for x, y in SPAWNS)
HEARTBEAT = 2
TICK_SECONDS = 0.1
RADIUS = 0.15


def station(task, drone):
    x, y = POINTS[task]
    return (x, y, 0.45 + (drone - 1) * 0.25)


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest()


class Plan:
    def __init__(self):
        self.members = list(DRONES)
        self.epoch = 0
        self.owners = [DRONES[i % 4] for i in range(len(POINTS))]
        self.done = {}

    def apply(self, ordered):
        # A completion from the old owner in the same slot wins over reassignment.
        for kind, author, item in ordered:
            if kind == 'done' and author in self.members and self.owners[item] == author:
                self.done.setdefault(item, author)
        removed = {item for kind, author, item in ordered
                   if kind == 'remove' and author in self.members and item in self.members}
        if removed:
            self.members = [i for i in self.members if i not in removed]
            self.epoch += 1
            load = {i: sum(owner == i and t not in self.done
                           for t, owner in enumerate(self.owners)) for i in self.members}
            for task, owner in enumerate(self.owners):
                if task not in self.done and owner in removed:
                    new = min(load, key=lambda i: (load[i], i))
                    self.owners[task] = new
                    load[new] += 1

    def snapshot(self):
        return (self.epoch, tuple(self.members), tuple(self.owners), tuple(sorted(self.done.items())))


class Replica:
    def __init__(self, drone, delay, faults, mode, clock_sync=False, membership="heartbeat"):
        self.drone = drone
        self.delay = delay
        self.rounds = faults + 1 if mode == 'distributed' else 2
        self.mode = mode
        self.clock = ClockSync(drone, delay) if clock_sync else None
        self.plan = Plan()
        self.ring = RingMembership(drone, delay) if membership == "ring" else None
        self.last_seen = dict.fromkeys(DRONES, 0)
        self.suspected = set()
        self.known = set()
        self.sealed = False
        self.chain = digest(self.plan.snapshot())
        self.task = None
        self.arrivals = 0
        self.last_sample = None
        self.reached = None

    def step(self, tick, inbox, sample):
        events, packets, clock_inbox = [], [], []
        for kind, sender, slot, payload in inbox:
            if kind == 'alive':
                self.last_seen[sender] = tick
            elif kind in CLOCK_MESSAGES:
                clock_inbox.append((kind, sender, *payload))
            elif kind == 'check_in':
                self.ring.receive(sender, payload)
            else:
                # At the delivery boundary the inbox still belongs to the previous slot.
                assert slot == (tick - 1) // (self.delay * self.rounds)
                self.known.update(payload)
                if kind == 'seal':
                    self.sealed = True

        length = self.delay * self.rounds
        slot, offset = divmod(tick, length)
        if offset == 0 and tick:
            deliver = self.mode == 'distributed' or self.sealed
            if deliver:
                ordered = tuple(sorted(self.known))
                if self.ring is None:
                    self.plan.apply(ordered)
                else:
                    self.ring.apply(self.plan, ordered, events)
                snapshot = self.plan.snapshot()
                self.chain = digest((self.chain, slot - 1, ordered, snapshot))
                events.append(('commit', (slot - 1, self.chain, snapshot, ordered)))
            self.known.clear()
            self.sealed = False

        if self.ring is not None:
            self.ring.step(tick, self.plan, events, packets)
        else:
            if tick % HEARTBEAT == 0:
                packets.append(('alive', DRONES, ()))
            for peer in self.plan.members:
                if (peer != self.drone and peer not in self.suspected
                        and tick - self.last_seen[peer] > HEARTBEAT + self.delay):
                    self.suspected.add(peer)
                    events.append(('suspect', peer))

        next_task = self.task
        if (next_task is None or next_task in self.plan.done
                or self.plan.owners[next_task] != self.drone):
            next_task = next((t for t, owner in enumerate(self.plan.owners)
                              if owner == self.drone and t not in self.plan.done), None)
        if next_task != self.task:
            self.task, self.reached, self.arrivals = next_task, None, 0
            self.last_sample = None
        if self.task is not None and sample is not None and self.reached is None:
            sequence, xyz = sample
            if sequence != self.last_sample:
                self.last_sample = sequence
                inside = math.dist(xyz, station(self.task, self.drone)) <= RADIUS
                self.arrivals = self.arrivals + 1 if inside else 0
                if self.arrivals >= 2:
                    self.reached = self.task
                    events.append(('inspect', (self.task, sequence, xyz)))

        if offset == 0:
            if self.ring is None:
                proposals = {('remove', self.drone, p) for p in self.suspected if p in self.plan.members}
            else:
                proposals = self.ring.proposals(self.plan)
            if self.reached is not None:
                proposals.add(('done', self.drone, self.reached))
            if self.mode == 'distributed' or self.drone == 1:
                self.known.update(proposals)
            recipients = DRONES if self.mode == 'distributed' else (1,)
            packets.append(('flood', recipients, tuple(sorted(proposals))))
        elif offset % self.delay == 0:
            if self.mode == 'distributed':
                packets.append(('flood', DRONES, tuple(sorted(self.known))))
            elif self.drone == 1:
                self.sealed = True
                packets.append(('seal', DRONES, tuple(sorted(self.known))))
        if self.clock is not None:
            clock_packets, clock_events = self.clock.step(tick, clock_inbox)
            packets.extend(clock_packets)
            events.extend(clock_events)
        return slot, packets, events, self.task, len(self.plan.done) == len(POINTS)


def agent(pipe, drone, delay, faults, mode, clock_sync=False, membership="heartbeat"):
    replica = Replica(drone, delay, faults, mode, clock_sync=clock_sync, membership=membership)
    try:
        while True:
            message = pipe.recv()
            if message is None:
                return
            pipe.send(replica.step(*message))
    except EOFError:
        return
    finally:
        pipe.close()
