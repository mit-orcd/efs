#!/usr/bin/env python3
"""K021 Hc. Exercise the real threaded verdict path without starting a cluster."""
import concurrent.futures.thread  # load the executor before substituting the driver clock
import runpy
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'scripts/evidence/k21/seven_clients.py'


def exercise(fault=''):
    sampled = threading.Event()
    clock = threading.local()

    def now():
        return getattr(clock, 't', 0.0)
    verdicts = {}
    stops = []

    def row(key, ok, detail):
        if key in verdicts:
            raise AssertionError(f'duplicate verdict for {key}')
        verdicts[key] = ok

    def suite(args, **kwargs):
        name = Path(args[2]).name
        kwargs['stdout'].close()

        def wait():
            if not sampled.wait(5):
                raise AssertionError('sampler did not run')
            return int(name == 'm2' and fault == 'suite')

        return NS(wait=wait, poll=lambda: 0 if name == 'm2' and fault == 'late' else None)

    def run(args, **kwargs):
        if args[1] == 'stop':
            name = Path(args[2]).name
            stops.append(name)
            if name == 'm2' and fault in ('boundary', 'slow'):
                clock.t = now() + (600.0 if fault == 'boundary' else 600.0001)
            if name == 'm2' and fault == 'lost stop':
                raise OSError('helper failed to start')
            return NS(returncode=int(name == 'm2' and fault == 'stop rc'), stdout='', stderr='')
        name = Path(args[1]).parents[1].name
        if (name == 'm0' and fault == 'timeout') or (name == 'm6' and fault == 'prefix'):
            sampled.set()
            raise subprocess.TimeoutExpired(args, 60)
        if name == 'm6':
            sampled.set()
        return NS(returncode=1 if fault == 'query rc' else (75 if name == 'm2' else 0), stderr=b'')

    def mount(cluster, member, name):
        return NS(path=Path(name), p=NS(wait=lambda timeout: int(fault == 'exit')),
                  text=lambda: '' if fault == 'revoke' else 'session revoked at unmount rc=0')

    with tempfile.TemporaryDirectory() as work:
        common = NS(ROOT=ROOT, parse=lambda *_: NS(work=Path(work), members=3, jobs=8, quota='16G'),
                    Verdicts=lambda: NS(row=row), base_env=lambda _: {}, cluster=lambda *_: None,
                    form=lambda *a, **kw: None, Mount=mount, main=lambda body, *a: body())
        with patch.dict(sys.modules, common=common), patch.object(sys, 'path', sys.path.copy()), \
                patch.object(subprocess, 'Popen', suite), patch.object(subprocess, 'run', run), \
                patch.dict(sys.modules, time=NS(monotonic=now, time=now)):
            try:
                runpy.run_path(str(DRIVER), run_name='__main__')
            except SystemExit as exc:
                if exc.code is not None:
                    raise
    if sorted(stops) != [f'm{i}' for i in range(7)]:
        raise AssertionError(stops)
    return verdicts


class SevenClients(unittest.TestCase):
    def test_verdicts(self):
        for fault in ('', 'suite', 'timeout', 'prefix', 'query rc', 'late', 'lost stop', 'stop rc', 'exit', 'revoke',
                      'boundary', 'slow'):
            with self.subTest(fault=fault):
                self.assertEqual(exercise(fault), {
                    'K21-suites': fault not in ('suite', 'timeout', 'prefix', 'query rc', 'late'),
                    'K21-stop': fault not in ('lost stop', 'stop rc', 'exit', 'revoke', 'slow'),
                })


if __name__ == '__main__':
    unittest.main()
