import json
import tempfile
import unittest
from pathlib import Path

from swarm.clock import ClockSync
from swarm.mission import run


class ClockSynchronization(unittest.TestCase):
    def test_asymmetric_delay_and_continuous_correction(self):
        clock = ClockSync(2, delay=2)
        self.assertEqual(clock.step(0, [])[0], [('clock_request', (1,), (0, None))])
        _, events = clock.step(3, [('clock_reply', 1, 0, 1)])
        reading = events[0][1]
        self.assertLessEqual(abs(reading['estimate_ticks'] - 3), reading['precision_ticks'])
        self.assertAlmostEqual(clock.logical(3), reading['estimate_ticks'])

        retry = clock.next_request
        clock.step(retry, [])
        received = retry + 3
        before = clock.logical(received)
        _, events = clock.step(received, [('clock_reply', 1, retry, retry + 2)])
        self.assertEqual(events[0][0], 'clock_sync')
        self.assertAlmostEqual(clock.logical(received), before)
        self.assertGreater(clock.logical(received + 1), before)
        after_slew = received + 16
        self.assertAlmostEqual(clock.logical(after_slew),
                               events[0][1]['estimate_ticks'] + 16 * clock.rate)

    def test_timeout_retries_ignore_stale_reply(self):
        clock = ClockSync(2, delay=2)
        clock.step(0, [])
        self.assertEqual(clock.step(3, []), ([], []))
        self.assertEqual(clock.step(4, [('clock_reply', 1, 0, 2)]),
                         ([('clock_request', (1,), (4, None))], []))
        clock.step(7, [])
        clock.step(8, [])
        self.assertEqual(clock.step(11, []), ([], [('clock_unavailable', 3)]))
        self.assertFalse(clock.synchronized)

    def test_clock_master_crash_does_not_change_mission(self):
        scenario = dict(crashes=[(1, 12, 0)])
        baseline = run(**scenario)
        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory) / 'clock.jsonl'
            result = run(**scenario, clock_sync=True, trace=trace)
            events = [json.loads(line)['event'] for line in trace.read_text().splitlines()]
        self.assertIn('clock_sync', events)
        self.assertIn('clock_unavailable', events)
        self.assertTrue(result['complete'])
        for key in ('ticks', 'final_plan', 'failures', 'conflicts'):
            self.assertEqual(result[key], baseline[key])
