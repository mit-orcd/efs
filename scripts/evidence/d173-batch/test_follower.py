"""Artificial windows for testing the follower timing analyzer."""
from collections import defaultdict
import unittest

from analyze import in_capture
from follower import Intervals, join_frames, phase, windows


class FollowerTest(unittest.TestCase):
    def test_reply_crossing_idle_cut(self):
        reply = (101, 2, 1, 0, 0, 91, 0)
        self.assertTrue(in_capture("R", reply, 100, {2: 91}))
        self.assertFalse(in_capture("R", reply, 100, {2: 90}))
        self.assertFalse(in_capture("A", reply, 100, {2: 91}))
        self.assertFalse(in_capture("R", (101, 2, 1, 0, 90, 91, 0), 100, {2: 91}))

    def test_one_clock(self):
        # The follower has an unrelated clock origin.
        ev = {"P": [(5030, 2, 5010, 0), (5070, 0, 5040, 0)]}
        pump = Intervals(ev)
        self.assertEqual(pump.overlap(5020, 5060, 0), (20, 10))
        self.assertEqual(pump.overlap(5030, 5040, 0), (0, 0))
        with self.assertRaises(ValueError):
            Intervals({"P": [(10, 2, 5, 1)]})

    def test_shared_barrier(self):
        # The optional fifth field is the other group plus one. Group
        # zero must survive encoding, with only one interval on the pump.
        pump = Intervals({"P": [(30, 2, 10, 0, 1, 0, 0), (50, 0, 30, 0, 3, 0, 0)]})
        for group in (0, 2):
            self.assertEqual(pump.overlap(20, 45, group), (25, 0))
        self.assertEqual(pump.overlap(20, 45, 3), (0, 25))

    def test_follower_state(self):
        for t, name in [(9, "before_sync"), (10, "in_sync"), (20, "covered"),
                        (30, "reply_started")]:
            self.assertEqual(phase(t, {"W":30}, 10, 20), name)

    def test_repeated_frame(self):
        left, right = defaultdict(list), defaultdict(list)
        def request(phase, t):
            # The sender stripped a read context after admitting its probe.
            dest = left if phase in "EWYO" else right
            dest[phase].append((t, 0, 0, 1, 3, 5, 1 if phase == "E" else 0))
        for offset in (0, 55000):
            for stage, t in zip("EWYORGJ", (100, 101, 103, 104, 5000, 5050, 5100)):
                request(stage, t+offset)
        left["U"] = [(100, 0, 1, 0, 0, 0, 0), (55100, 0, 1, 3, 5, 10, 1)]
        left["T"] = [(100, 0, 1, 3, 5, 1, 0), (55100, 0, 1, 3, 5, 1, 0)]
        frames, _ = join_frames([left, right])
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[1]["age"], 55000)
        # Now the previous batch was 3..5 but the retry starts at 4.
        for stage in "EWYORGJUT":
            stream = (right if stage in "RGJ" else left)[stage]
            item = list(stream[1])
            item[3 if stage in "UT" else 4] = 4
            stream[1] = tuple(item)
        with self.assertRaisesRegex(ValueError, "missing suffix"):
            join_frames([left, right])
        left["Z"] = [(42000, 0, 1, 3, 5, 3, 1)]
        frames, _ = join_frames([left, right])
        self.assertEqual(frames[1]["age"], 55000)
        right["J"].pop()
        with self.assertRaises(ValueError):
            join_frames([left, right])

    def test_retry_deadline_and_suffix(self):
        ev = {"U": [(77, 0, 1, 8, 11, 9, 1)], "T": [(77, 0, 1, 8, 17, 1, 0)],
              "Z": [(79, 0, 1, 8, 17, 11, 1)]}
        with self.assertRaises(ValueError):
            windows([ev])
        ev["U"][0] = (77, 0, 1, 8, 11, 10, 1)
        _, partial = windows([ev])
        self.assertEqual(partial[0, 0, 1, 12], [(79, 17)])


if __name__ == "__main__":
    unittest.main()
