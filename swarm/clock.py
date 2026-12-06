"""Probabilistic master/worker clock synchronization from the CS 386C lecture."""

MASTER = 1
CLOCK_MESSAGES = ('clock_request', 'clock_reply')
MAX_DRIFT = 0.001
MIN_DELAY = 1
ATTEMPTS = 3


class ClockSync:
    """Synchronize modeled hardware clocks without changing mission slot timing."""

    def __init__(self, drone, delay):
        self.drone = drone
        self.rate = 1 + MAX_DRIFT * (drone - MASTER) / 3
        self.initial_offset = (drone - MASTER) * 2
        self.timeout = delay + MIN_DELAY
        self.slew_ticks = 16
        self.period = max(40, 2 * self.slew_ticks + self.timeout)
        self.next_request = 0
        self.pending = None
        self.attempts = 0
        self.synchronized = False
        self.slew_start = 0
        self.previous_offset = 0
        self.target_offset = 0

    def hardware(self, tick):
        return tick * self.rate + self.initial_offset

    def logical(self, tick):
        hardware = self.hardware(tick)
        progress = min(1, (hardware - self.slew_start) / self.slew_ticks)
        return hardware + self.previous_offset + progress * (
            self.target_offset - self.previous_offset)

    def step(self, tick, inbox):
        packets, events = [], []
        if self.drone == MASTER:
            for kind, sender, request, _ in inbox:
                if kind == 'clock_request':
                    packets.append(('clock_reply', (sender,), (request, self.hardware(tick))))
            return packets, events

        for kind, sender, request, stamp in inbox:
            if kind != 'clock_reply' or sender != MASTER or request != self.pending:
                continue
            hardware = self.hardware(tick)
            round_trip = hardware - self.hardware(request)
            # Bound the return leg using the minimum one-way delay and clock drift.
            earliest = stamp + MIN_DELAY * (1 - MAX_DRIFT)
            latest = stamp + (round_trip / (1 - MAX_DRIFT) - MIN_DELAY) * (1 + MAX_DRIFT)
            estimate = (earliest + latest) / 2
            old_time = self.logical(tick)
            if self.synchronized:
                # Extend the slew if needed to keep the logical clock moving forward.
                self.slew_ticks = max(16, 2 * abs(estimate - old_time))
            self.slew_start = hardware
            self.target_offset = estimate - hardware
            self.previous_offset = old_time - hardware if self.synchronized else self.target_offset
            self.synchronized = True
            self.pending = None
            self.attempts = 0
            self.next_request = tick + self.period
            events.append(('clock_sync', {
                'round_trip_ticks': round_trip, 'estimate_ticks': estimate,
                'precision_ticks': (latest - earliest) / 2,
                'logical_before_ticks': old_time, 'logical_after_ticks': self.logical(tick),
            }))

        if self.pending is not None and tick >= self.pending + self.timeout:
            self.pending = None
            if self.attempts == ATTEMPTS:
                events.append(('clock_unavailable', self.attempts))
                self.attempts = 0
                self.next_request = tick + self.period
            else:
                self.next_request = tick + 1
        if self.pending is None and tick >= self.next_request:
            self.pending = tick
            self.attempts += 1
            packets.append(('clock_request', (MASTER,), (tick, None)))
        return packets, events
