import json
import tempfile
import unittest
from pathlib import Path

from swarm.membership import RingMembership
from swarm.mission import run
from swarm.protocol import Plan


class SuccessorMembership(unittest.TestCase):
    def test_check_in_at_deadline_prevents_suspicion(self):
        ring = RingMembership(1, delay=2)
        plan = Plan()
        events, packets = [], []
        ring.step(0, plan, events, packets)
        self.assertEqual(packets, [('check_in', (2,), (0, 0))])
        ring.receive(4, (0, 0))
        ring.step(2, plan, events, packets)
        self.assertEqual(events, [])
        ring.step(3, plan, events, packets)
        ring.receive(4, (0, 0))  # A stale check-in cannot answer the next round.
        ring.step(5, plan, events, packets)
        self.assertEqual(events, [('suspect', 4)])

    def test_reform_collects_joins_before_changing_assignments(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory) / 'trace.jsonl'
            result = run(membership='ring', crashes=[(1, 12, 0)], trace=trace)
            commits = [r['value'] for r in map(json.loads, trace.read_text().splitlines())
                       if r['event'] == 'commit' and r['drone'] == 2]
        reform = next(i for i, commit in enumerate(commits)
                      if any(proposal[0] == 'reform' for proposal in commit[3]))
        self.assertEqual(commits[reform][2][1], [1, 2, 3, 4])
        self.assertEqual(commits[reform + 1][2][1], [2, 3, 4])
        self.assertEqual({proposal[1] for proposal in commits[reform + 1][3]
                          if proposal[0] == 'join'}, {2, 3, 4})
        self.assertTrue(result['complete'])
        self.assertEqual(result['conflicts'], 0)

    def test_adjacent_crashes_with_one_survivor(self):
        result = run(membership='ring', faults=3,
                     crashes=[(2, 12, 1), (3, 14, 1), (4, 16, 1)])
        self.assertTrue(result['complete'])
        self.assertEqual(result['final_plan'][1], (1,))
        self.assertEqual(result['inspected'], 12)
        self.assertTrue(all(failure['recovery_ticks'] is not None
                            for failure in result['failures'].values()))
