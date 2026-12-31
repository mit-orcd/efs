#!/usr/bin/env python3
"""The original fresh-log check stays mandatory without a saved cut."""
from pathlib import Path
import tempfile
import unittest
from analyze import bound_progress, check_prefix, expand


class PrefixTests(unittest.TestCase):
    def test_shutdown_election(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            def cut(name, zero):
                (d / name).write_text((f"kvdigest group=0 applied={zero} commit={zero}\n"
                                       "kvdigest group=2 applied=20 commit=20\n") * 3)
            cut("origin.txt", 10)
            cut("pre.txt", 12)
            leader = "raft: group=0 became leader term=21 noop=12 commit=11 applied=11\n"
            late = "raft: group=0 prevote granted for=0 term=21 cand_last=11/20 my_last=10/19\n"
            second = "raft: group=2 became leader term=3 noop=21 commit=20 applied=20\n"
            (d / "n1.log").write_text(leader + second)
            (d / "n3.log").write_text(late + second)
            rows = [(1, 0, 21, 12), (2, 0, 21, 13), (3, 2, 3, 21)]
            end = {0: 13, 2: 21}
            check_prefix(d, {"L": rows}, end, 1)
            check_prefix(d, {"L": [(0, 0, 20, 11)] + rows}, end, 3)
            with self.assertRaises(ValueError):
                check_prefix(d, {"L": rows}, end, 3)
            with self.assertRaises(ValueError):
                check_prefix(d, {"L": rows[1:]}, end, 1)
            (d / "n3.log").write_text(late.replace("prevote", "vote") + second)
            check_prefix(d, {"L": [(0, 0, 20, 11)] + rows}, end, 3)
            with self.assertRaises(ValueError):
                check_prefix(d, {"L": rows}, end, 3)
            (d / "n1.log").write_text(second)
            with self.assertRaises(ValueError):
                check_prefix(d, {"L": rows}, end, 1)

    def test_saved_match(self):
        samples = [(1, 0, 2, 0, 5000000, 1, 2), (2, 0, 2, 5000000, 5000001, 1, 2),
                   (3, 2, 4, 0, 4000001, 0, 1)]
        events = {key: samples[:] for key in "ADC"}
        bound_progress(events, {0: 5000000, 2: 4000000})
        for rows in events.values():
            self.assertEqual(list(expand(rows)), [(0, 2, 5000001), (2, 4, 4000001)])
            self.assertEqual(rows[0][0], 1)
        events["A"] = [(1, 0, 2, 3, 2, 1, 2)]
        with self.assertRaises(ValueError):
            bound_progress(events, {0: 5000000})

    def test_restart(self):
        def heads(a, b):
            return "".join(f"kvdigest group={g} applied={i} commit={i}\n" * 3
                           for g, i in ((0, a), (2, b)))

        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            logs = {"L": [(1, 0, 2, 1), (3, 2, 2, 1)]}
            check_prefix(d, logs, {0: 1, 2: 1})
            logs = {"L": [(1, 0, 2, 11), (2, 0, 2, 12), (3, 2, 2, 21)]}
            end = {0: 12, 2: 21}
            with self.assertRaises(ValueError):
                check_prefix(d, logs, end)
            (d / "origin.txt").write_text(heads(10, 20))
            (d / "pre.txt").write_text(heads(11, 20))
            check_prefix(d, logs, end)
            for rows in (logs["L"][1:], logs["L"][:-1], logs["L"][::-1],
                         [logs["L"][0]] + logs["L"]):
                with self.assertRaises(ValueError):
                    check_prefix(d, {"L": rows}, end)
            for text in (heads(9, 20), heads(12, 20), heads(11, 20).replace("commit=11", "commit=9", 1)):
                (d / "pre.txt").write_text(text)
                with self.assertRaises(ValueError):
                    check_prefix(d, logs, end)


class PhysicalTests(unittest.TestCase):
    def test_view_overlap(self):
        from analyze import ROW
        from physical import view_intervals, overlap_us
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            n = d / "n1.bin"
            def row(tag, a, b, same=1):
                return ROW.pack(ord("X"), b + 2, tag, a, b, 0, 7, same)
            # Release may precede recording. Use interval fields, not file order.
            n.write_bytes(row(5, 20, 80) + row(4, 25, 82) + row(5, 5, 10))
            scans, writes = view_intervals(d, 1)
            self.assertEqual(overlap_us(8, 23, scans), 5)
            self.assertEqual(overlap_us(10, 20, scans), 0)
            self.assertEqual(overlap_us(25, 82, scans), 55)
            self.assertEqual(overlap_us(70, 78, writes), 8)
            for bad in (row(5, 1, 40) + row(5, 30, 50), row(4, 5, 20, 0), row(4, 6, 5)):
                n.write_bytes(bad)
                with self.assertRaises(ValueError):
                    view_intervals(d, 1)

    def test_pass_clock(self):
        from physical import maintenance
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "n3.log"
            log.write_text('2026-12-30T11:01:02.000Z batch-obs {"mono_us":1000000}\n'
                           '2026-12-30T11:01:02.123Z raft-host: gc-pass ms=29 orphan=28\n'
                           '2026-12-30T11:01:07.000Z batch-obs {"mono_us":6000000}\n')
            self.assertEqual(maintenance(log), (0, [(1094000, 1123000, 28000)]))


if __name__ == "__main__":
    unittest.main()
