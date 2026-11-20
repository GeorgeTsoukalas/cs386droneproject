"""Per-drone actuators. The test supervisor retains landing authority after a crash."""
import math
import time

from .protocol import SPAWNS, station


class Model:
    """Kinematic fixture for repeatable protocol experiments, in metres per tick."""
    def __init__(self, drone):
        self.drone = drone
        self.xyz = (*SPAWNS[drone - 1], 0.0)
        self.sequence = 0

    def sample(self):
        return self.sequence, self.xyz

    def command(self, task):
        target = station(task, self.drone) if task is not None else self.xyz
        distance = math.dist(self.xyz, target)
        fraction = min(1, 0.065 / distance) if distance else 0
        self.xyz = tuple(a + fraction * (b - a) for a, b in zip(self.xyz, target))
        self.sequence += 1

    def land(self):
        self.xyz = (*self.xyz[:2], 0.0)

    def close(self):
        pass


class CrazySim:
    """One persistent local UDP link, one telemetry stream, one flight commander."""
    def __init__(self, drone):
        from cflib.crazyflie import Crazyflie
        from cflib.crazyflie.log import LogConfig

        self.drone = drone
        self.cf = Crazyflie(rw_cache=f'./cache/swarm-{drone}')
        self.pose = None
        self.received = 0
        self.error = None
        self.airborne = False
        self.landing = False
        self.target = None
        self.log = LogConfig('Inspection', 100)
        for axis in 'xyz':
            self.log.add_variable('stateEstimate.' + axis, 'float')
        self.log.data_received_cb.add_callback(self._record)
        self.log.error_cb.add_callback(lambda cfg, msg: self._fail(msg))
        self.cf.connection_failed.add_callback(lambda uri, msg: self._fail(msg))
        self.cf.connection_lost.add_callback(lambda uri, msg: self._fail(msg))
        self.cf.fully_connected.add_callback(self._connected)
        self.cf.open_link(f'udp://127.0.0.1:{19849 + drone}')

    def _fail(self, msg):
        self.error = msg

    def _connected(self, uri):
        try:
            self.cf.param.set_value('commander.enHighLevel', '1')
            self.cf.log.add_config(self.log)
            self.log.start()
        except Exception as exc:
            self._fail(str(exc))

    def _record(self, timestamp, data, config):
        xyz = tuple(data['stateEstimate.' + axis] for axis in 'xyz')
        if all(math.isfinite(v) for v in xyz):
            self.pose = timestamp, xyz
            self.received = time.monotonic()

    def sample(self):
        if self.error or (self.pose and time.monotonic() - self.received > 4):
            raise RuntimeError(f'D{self.drone} telemetry failed: {self.error or "stale pose"}')
        return self.pose

    def command(self, task):
        if task is None:
            return
        _, xyz = self.sample()
        target = station(task, self.drone)
        hl = self.cf.high_level_commander
        if not self.airborne:
            hl.takeoff(target[2], 2.0)
            self.airborne = True
            self.target = None
        elif self.target != task and abs(xyz[2] - target[2]) < 0.13:
            hl.go_to(*target, 0.0, max(1.2, math.dist(xyz, target) / 0.45))
            self.target = task

    def land(self):
        if self.airborne and not self.landing:
            self.cf.high_level_commander.land(0.0, 2.5)
            self.landing = True

    def close(self):
        try:
            if self.airborne:
                self.cf.high_level_commander.stop()
        finally:
            self.cf.close_link()
