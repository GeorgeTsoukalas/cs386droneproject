"""Synchronous successor check-ins for a fixed set of crash-stop agents."""


class RingMembership:
    def __init__(self, drone, delay):
        self.drone = drone
        self.delay = delay
        self.check = None
        self.checked_in = False
        self.suspected = None
        self.reforming = False

    def receive(self, sender, payload):
        if self.check is not None and (sender, *payload) == self.check:
            self.checked_in = True

    def step(self, tick, plan, events, packets):
        if self.check is not None:
            predecessor, _, sent = self.check
            if tick == sent + self.delay:
                if not self.checked_in and self.suspected is None:
                    self.suspected = predecessor
                    events.append(('suspect', predecessor))
                self.check = None

        if len(plan.members) > 1 and tick % (self.delay + 1) == 0:
            position = plan.members.index(self.drone)
            predecessor = plan.members[position - 1]
            successor = plan.members[(position + 1) % len(plan.members)]
            self.check = predecessor, plan.epoch, tick
            self.checked_in = False
            packets.append(('check_in', (successor,), (plan.epoch, tick)))

    def proposals(self, plan):
        if self.reforming:
            return {('join', self.drone, plan.epoch)}
        if self.suspected is not None:
            return {('reform', self.drone, plan.epoch)}
        return set()

    def apply(self, plan, ordered, events):
        if self.reforming:
            joined = {author for kind, author, epoch in ordered
                      if kind == 'join' and epoch == plan.epoch}
            # Every live replica's own join must be present in the common batch.
            removed = [member for member in plan.members if member not in joined]
            for member in removed:
                events.append(('absent', member))
            plan.apply((*ordered, *(('remove', self.drone, member) for member in removed)))
            self.reforming = False
            self.check = None
            self.suspected = None
        else:
            plan.apply(ordered)
            self.reforming = any(kind == 'reform' and epoch == plan.epoch
                                 for kind, _, epoch in ordered)
