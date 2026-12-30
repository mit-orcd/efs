"""Checks on artificial traces. No cluster or filesystem writes needed."""
import unittest
from collections import defaultdict

from analyze import creates, leaders, ledger, occupancy, sends


class BatchTest(unittest.TestCase):
    def setUp(self):
        # The second entry lands during the first syscall.
        self.events = defaultdict(list, {
            "L": [(10, 0, 1, 1, 1, 100, 1), (30, 0, 1, 2, 2, 200, 1)],
            "S": [(51, 0, 1, 100, 20, 50, 0), (71, 1, 2, 200, 55, 70, 100)],
            "D": [(52, 0, 1, 0, 1, 0, 0), (72, 0, 1, 1, 2, 0, 0)],
            "A": [(45, 0, 1, 0, 2, 1, 0), (54, 0, 1, 0, 2, 2, 0)],
            "C": [(56, 0, 1, 0, 2, 6, 0)],
            "I": [(60, 0, 1, 1, 0, 0, 0), (61, 0, 1, 2, 0, 0, 0)],
            "B": [(90, 0, 1, 2, 15, 42, 19)],
            "F": [(89, 0, 1, 2, 20, 80, 19)]
        })

    def proof(self):
        return leaders([self.events], [ledger(self.events)])

    def test_inflight_append_excluded(self):
        covered, _ = ledger(self.events)
        self.assertEqual(covered[(0, 1, 2)][4], 1)
        self.events["S"][0] = (51, 0, 2, 100, 20, 50, 0)
        with self.assertRaises(ValueError):
            ledger(self.events)

    def test_two_followers_can_precede_leader_disk(self):
        row, = creates(1, self.events, self.proof())
        self.assertEqual(row["quorum"], 34)
        self.assertEqual(row["append_quorum"], 24)
        self.assertEqual(row["decision"], 2)
        self.assertEqual(row["after_submit"], 0)

    def test_missing_match_proof(self):
        self.events["A"].pop()
        with self.assertRaises(ValueError):
            list(creates(1, self.events, self.proof()))

    def test_forwarded_request_separate_clocks(self):
        remote = {"I": [(t+1000, *rest) for t, *rest in self.events["I"]]}
        remote["B"] = [(1090, 0, 0, 2, 1015, 42, 19)]
        remote["F"] = [(1089, 0, 0, 2, 1020, 1080, 19)]
        row, = creates(2, remote, self.proof())
        self.assertIsNone(row["quorum"])
        self.assertEqual(row["append_quorum"], 24)
        self.assertEqual(row["proposal_verdict"], 69)


    def test_repeated_window(self):
        self.events["T"] = [(40, 0, 1, 1, 2, 1, 0), (42, 0, 1, 2, 2, 1, 0)]
        tx = sends([self.events])
        self.assertEqual(tx[0, 1, 1, 2], [40])
        self.assertEqual(tx[0, 1, 2, 2], [40, 42])

    def test_overlapping_handlers(self):
        rows = [dict(origin=1, enter_us=a, verdict_us=b) for a, b in [(0, 3), (1, 2), (2, 4)]]
        self.assertEqual(occupancy(rows)["peak"], 2)
        self.assertEqual(occupancy(rows)["mean"], 1.5)
        rows[0]["origin"] = 2
        with self.assertRaises(ValueError):
            occupancy(rows)


if __name__ == "__main__":
    unittest.main()
