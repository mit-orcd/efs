"""Inert K397 stamped logs only. No daemon, mount or live clock."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import classify

BEGIN = 'fsync-begin ino=7'
END = 'fsync-end rc=-5'
OPEN = 'admit-begin ino=7 ci=0'
CLOSE = 'admit-end ino=7 ci=0 rc=0'
OK = 'nid=1 grp=2 cmd=39 xrc=0 rc=0 ms=1'


def stamp(sec, msg, tid=1):
    kind = 'x' if msg.startswith('nid=') else 't'
    return f'2026-03-08T01:59:{str(sec).zfill(2)}Z k397{kind} tid={tid} {msg}\n'


class Logs(unittest.TestCase):
    def one(self, *lines):
        calls, issues = classify.classify(lines)
        self.assertFalse(issues, issues)
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_exact_rc_and_window(self):
        for rc in ('-50', '-51', '0'):
            self.assertFalse(self.one(stamp(0, BEGIN), stamp(40, 'fsync-end rc='+rc))['eio_over_31s'])
        for end, expected in [(31, False), ('31.000000001', True)]:
            c = self.one(stamp(0, BEGIN), stamp(end, END))
            self.assertEqual(c['elapsed_ms'], 31000)
            self.assertEqual(c['eio_over_31s'], expected)

    def test_movement(self):
        for end, over in [(34, False), ('34.001', True)]:
            c = self.one(stamp(0, BEGIN), stamp(1, OPEN), stamp(2, OK), stamp(3, CLOSE), stamp(end, END))
            self.assertEqual(c['admit_ok_ms'], 2000)
            self.assertEqual(c['proxy_over_32s'], over)
        for exchange in [OK.replace('xrc=0', 'xrc=1'), OK.replace('39', '112'), 'nid=1 grp=2 cmd=39 noconn']:
            c = self.one(stamp(0, BEGIN), stamp(1, OPEN), stamp(2, exchange), stamp(3, CLOSE), stamp(40, END))
            self.assertIsNone(c['admit_ok_ms'])

    def test_delegation(self):
        busy = OK.replace('39', '112').replace(' rc=0', ' rc=-13')
        for sec, count in [('25.999', 0), (26, 1)]:
            c = self.one(stamp(0, BEGIN), stamp(1, OPEN), stamp(2, busy), stamp(sec, 'admit-ledger rc=0'),
                         stamp(27, CLOSE), stamp(40, END))
            self.assertEqual(c['delegation_25s_proxies'], count)

    def test_interleaved_and_reused(self):
        calls, issues = classify.classify([stamp(0, BEGIN), stamp(1, BEGIN, 2), stamp(2, END, 2),
                                           stamp(3, END), stamp(4, BEGIN), stamp(40, END)])
        self.assertEqual(issues, [])
        self.assertEqual([c['elapsed_ms'] for c in calls], [3000, 1000, 36000])

    def test_incomplete(self):
        b, e = stamp(1, BEGIN), stamp(40, END)
        for records in [[], [b], [e], [b, b, e, e], [b, stamp(0, END)], [b, 'bad stamp', e],
                        [b, stamp(2, END+'x')], [b, stamp(2, 'fsync-end rc=')], [b, stamp(2, OPEN), e],
                        [b, stamp(2, OK), e], [b, stamp(2, OPEN), stamp(3, OK[:-4]), stamp(4, CLOSE), e]]:
            calls, issues = classify.classify(records)
            self.assertTrue(issues, records)
            self.assertTrue(all(c['incomplete'] and 'admit_ok_ms' not in c for c in calls))

    def test_inode_tail(self):
        for ino, expected in [(7, 'ambiguous'), (8, 'report-loop')]:
            calls, issues = classify.classify([stamp(0, BEGIN), stamp(1, f'fsync-begin ino={ino}', 2),
                                               '2026-03-08T01:59:39.900Z report-loop ino=7 rounds=1\n',
                                               stamp(40, END), stamp(45, END, 2)])
            self.assertEqual(calls[0]['tail_proxy'], expected)
            self.assertEqual(bool(issues), ino == 7)

    def test_tail_boundaries(self):
        for sec, expected in [('35', 'unrecorded'), ('35.001', 'recent exchange')]:
            c = self.one(stamp(0, BEGIN), stamp(1, OPEN), stamp(sec, OK), stamp(36, CLOSE), stamp(40, END))
            self.assertEqual(c['tail_proxy'], expected)
        for sec, expected in [('39.500', 'unrecorded'), ('39.501', 'dcache-flush-fail')]:
            c = self.one(stamp(0, BEGIN), f'2026-03-08T01:59:{sec}Z dcache-flush-fail ino=7 stage=put rc=-5\n',
                         stamp(40, END))
            self.assertEqual(c['tail_proxy'], expected)

    def test_physical_logs_and_truncated_return(self):
        fixture = ('2026-03-08T01:59:50.000Z k397t tid=1 fsync-begin ino=1\n'
                   '2026-03-08T03:00:32.000Z k397t tid=1 fsync-end rc=-5\n')
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / 'x'
            x.write_text(fixture)
            os.link(x, Path(d) / 'hard')
            (Path(d) / 'link').symlink_to('x')
            (Path(d) / 'copy').write_text(fixture)
            (Path(d) / 'other').write_text(fixture[:-1] + '0\n')
            (Path(d) / 'cut').write_text(fixture[:-1])
            for zone in ('UTC', 'America/New_York'):
                for args, count, ignored in [
                    (['x'], 1, 0), (['x', './x'], 1, 1), (['x', 'x'], 1, 1),
                    (['x*', '[x]'], 1, 1), (['x', 'link'], 1, 1), (['x', 'hard'], 1, 1),
                    (['x', 'copy'], 2, 0), (['other'], 0, 0), (['cut'], 0, 0)
                ]:
                    with self.subTest(zone=zone, args=args):
                        p = subprocess.run([sys.executable, '-B', classify.__file__, *args], cwd=d,
                                           env=dict(os.environ, TZ=zone), capture_output=True, text=True, timeout=5)
                        *logs, summary = map(json.loads, p.stdout.splitlines())
                        self.assertEqual(summary['eio_over_31s'], count)
                        self.assertEqual(summary['logs'], len(args) - ignored)
                        self.assertEqual(len(logs), summary['logs'])
                        self.assertEqual(p.returncode, 2 if args == ['cut'] else 0)
                        self.assertEqual(summary['incomplete'], args == ['cut'])
                        if ignored:
                            self.assertEqual(summary['ignored_duplicates'],
                                             [{'path': 'x' if args[1] == '[x]' else args[1], 'first': 'x'}])
                        if args == ['cut']:
                            self.assertIn('unterminated', str(logs[0]['issues']))
                        else:
                            for log in logs:
                                self.assertEqual(log['calls'][0]['elapsed_ms'], 3642000)

    def test_instances_and_utc(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('a', 'b'):
                (Path(d)/name).write_text(stamp(50, BEGIN) + stamp(32, END).replace('01:59:', '03:00:'))
            for zone in ('UTC', 'America/New_York'):
                for args, code in [(['a', 'b'], 0), (['missing*'], 2), ([], 2)]:
                    p = subprocess.run([sys.executable, '-B', classify.__file__, *args], cwd=d,
                                       env=dict(os.environ, TZ=zone), capture_output=True, text=True, timeout=5)
                    self.assertEqual(p.returncode, code, p.stderr)
                    *logs, summary = map(json.loads, p.stdout.splitlines())
                    self.assertEqual(summary['incomplete'], bool(code))
                    if not code:
                        self.assertEqual(summary['eio_over_31s'], 2)
                        self.assertEqual([r['calls'][0]['elapsed_ms'] for r in logs], [3642000]*2)


if __name__ == '__main__':
    unittest.main()
