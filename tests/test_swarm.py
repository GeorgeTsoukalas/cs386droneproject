import itertools
import json
import tempfile
import unittest
from pathlib import Path

from swarm.mission import run
from swarm.protocol import DRONES, Plan, Replica, station


class Agreement(unittest.TestCase):
    def test_simultaneous_completion_and_removal(self):
        plan = Plan()
        plan.apply([('done', 2, 1), ('done', 3, 0), ('remove', 4, 2)])
        self.assertEqual(plan.done, {1: 2})
        self.assertEqual(plan.members, [1, 3, 4])
        self.assertTrue(all(owner in plan.members for i, owner in enumerate(plan.owners) if i != 1))
        self.assertEqual(plan.epoch, 1)

    def test_crash_after_every_subset_of_initial_recipients(self):
        # D2 has a unique completed inspection. Crash D2 after an arbitrary subset
        # receives its first-round packet. The surviving replicas have separate memory.
        peers = (1, 3, 4)
        for mask in itertools.product((False, True), repeat=len(peers)):
            with self.subTest(mask=mask):
                nodes = {d: Replica(d, delay=1, faults=1, mode='distributed') for d in DRONES}
                for d, node in nodes.items():
                    node.step(0, [], (0, station(d - 1, d)))
                for d, node in nodes.items():
                    node.step(1, [], (1, station(d - 1, d)))
                source = nodes[2].step(2, [], None)[1][-1][2]
                self.assertIn(('done', 2, 1), source)
                echoes = {}
                for d, receives in zip(peers, mask):
                    nodes[d].step(2, [], None)
                    inbox = [('flood', 2, 1, source)] if receives else []
                    echoes[d] = nodes[d].step(3, inbox, None)[1][-1][2]
                histories = []
                for d in peers:
                    inbox = [('flood', peer, 1, payload) for peer, payload in echoes.items() if peer != d]
                    nodes[d].step(4, inbox, None)
                    histories.append(nodes[d].chain)
                    self.assertEqual(1 in nodes[d].plan.done, any(mask))
                self.assertEqual(len(set(histories)), 1)

    def test_repeated_sample_cannot_complete_inspection(self):
        node = Replica(1, delay=1, faults=1, mode='distributed')
        same_sample = (10, station(0, 1))
        for tick in range(4):
            node.step(tick, [], same_sample)
        self.assertIsNone(node.reached)

    def test_processes_recover_from_partial_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'trace.jsonl'
            result = run(crashes=[(2, 12, 1)], trace=trace)
            events = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertTrue(result['complete'])
        self.assertEqual(result['survivors'], [1, 3, 4])
        self.assertEqual(result['conflicts'], 0)
        partial = [e['value'] for e in events if e['event'] == 'partial_send']
        self.assertTrue(any(msg[0] == 'flood' and ['done', 2, 1] in msg[3] for msg in partial))
        self.assertEqual(dict(result['final_plan'][3])[1], 2)
        self.assertLessEqual(result['failures'][2]['detection_ticks'], 7)

    def test_entire_initial_group_except_one_fails(self):
        result = run(faults=3, crashes=[(1, 8, 1), (2, 9, 1), (3, 10, 1)])
        self.assertTrue(result['complete'])
        self.assertEqual(result['survivors'], [4])

    def test_fixed_sequencer_loses_progress(self):
        result = run(mode='central', crashes=[(1, 12, 0)], limit=80)
        self.assertFalse(result['complete'])
        self.assertTrue(result['consistent'])
        self.assertLess(result['inspected'], 12)

    def test_bound_enforced(self):
        with self.assertRaises(ValueError):
            run(faults=1, crashes=[(1, 5, 0), (2, 8, 0)])
