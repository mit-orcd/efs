#!/usr/bin/env python3
"""K121: complete-log regex counts share one read per node per observation."""
import re
import tempfile
import unittest
from pathlib import Path

import k33_daemons as k
import test_k121_late_entry as late


class CountsTest(unittest.TestCase):
    def test_observation_and_read_cost(self):
        class Fixture:
            reads = 0
            bytes = 0
            def last_run(self, i):
                text = ('x' * 100000 + '\ntruncate request begin\ntruncate request done\n')
                self.reads += 1
                self.bytes += len(text)
                return text
        baseline, batched = Fixture(), Fixture()
        for _ in range(100):
            began = len(re.findall('truncate request begin', late.logs(baseline)))
            done = len(re.findall('truncate request done', late.logs(baseline)))
            self.assertTrue(began == done > 0)
            self.assertTrue(late.completed(batched, 'truncate', 0, 0))
        self.assertEqual((baseline.reads, batched.reads), (600, 300))
        self.assertEqual(baseline.bytes, 2 * batched.bytes)
        print('100 completed polls: baseline reads=%d bytes=%d; batched reads=%d bytes=%d' %
              (baseline.reads, baseline.bytes, batched.reads, batched.bytes))

        class Arriving:
            reads = 0
            def last_run(self, i):
                self.reads += 1
                # A second request finishes between the old predicate's two full-log reads.
                n = 1 if self.reads <= 3 else 2
                return ('truncate request begin\ntruncate request done\n' * n) if i == 1 else ''
        old = Arriving()
        self.assertNotEqual(len(re.findall('truncate request begin', late.logs(old))),
                            len(re.findall('truncate request done', late.logs(old))))
        self.assertTrue(late.completed(Arriving(), 'truncate', 0, 0))

    def test_complete_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = k.Cluster.__new__(k.Cluster)
            c.dir = Path(tmp)
            calls = []
            original = c.log
            def log(i):
                text = original(i)
                calls.append((i, len(text)))
                return text
            c.log = log
            patterns = ('hook held', 'hook released', 'truncate request begin',
                        'truncate request done', r'held.*released', r'(hook) (held)',
                        r'boundary', r'(?s)held.*done', '')
            snapshots = [
                ['==== start old\nhook held\n==== start new\nhook hel', 'd\nbound', 'ary'],
                ['==== start new\nhook held\nhook released\n', 'truncate request begin\n', 'truncate request done'],
                ['==== start newer\n', '', ''],  # restart and truncate
                ['hook held\n', 'hook released\n', 'truncate request begin\ntruncate request done\n'],
            ]
            for step, texts in enumerate(snapshots):
                for i, text in enumerate(texts, 1):
                    path = c.dir / ('n%d.log' % i)
                    if step == 3:
                        replacement = path.with_suffix('.new')
                        replacement.write_text(text)
                        replacement.replace(path)  # rotation/replacement
                    else:
                        path.write_text(text)
                expected = tuple(len(re.findall(p, ''.join(t.rsplit('==== start', 1)[-1] for t in texts)))
                                 for p in patterns)
                calls.clear()
                self.assertEqual(late.counts(c, *patterns), expected)
                self.assertEqual([i for i, _ in calls], [1, 2, 3])
            # Partial append remains visible on the next observation (no cached snapshot).
            with (c.dir / 'n1.log').open('a') as out:
                out.write('hook hel')
            self.assertEqual(late.count(c, 'hook held'), 1)
            with (c.dir / 'n1.log').open('a') as out:
                out.write('d')
            self.assertEqual(late.count(c, 'hook held'), 2)
            calls.clear()
            self.assertFalse(late.released(c, 'hook'))
            self.assertEqual([i for i, _ in calls], [1, 2, 3])
            calls.clear()
            self.assertTrue(late.completed(c, 'truncate', 0, 0))
            self.assertEqual([i for i, _ in calls], [1, 2, 3])
            self.assertFalse(late.completed(c, 'truncate', 1, 1))
            (c.dir / 'n2.log').unlink()
            with self.assertRaises(FileNotFoundError):
                late.counts(c, 'hook')


if __name__ == '__main__':
    unittest.main()
