#!/usr/bin/env python3
"""The original fresh-log check stays mandatory without a saved cut."""
from pathlib import Path
import tempfile
import unittest
from analyze import bound_progress, check_prefix, expand


class PrefixTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
