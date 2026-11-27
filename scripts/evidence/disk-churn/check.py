#!/usr/bin/env python3
"""Deterministic local cleanup schedules against the unchanged canonical scanner.

Default: native descriptors + modeled openat2 boundary (NOT kernel proof).
--linux-openat2: real Linux x86_64 lookup with deterministic cleanup hooks.
No remote commands, workload launch, scanner edits, or changed guard limits.
"""
import errno
import hashlib
import importlib.util
import itertools
import os
from pathlib import Path
import platform
import sys
import tempfile
import unittest
from unittest.mock import patch

SCANNER = Path(__file__).resolve().parents[1] / 'k170-linux/disk_measure.py'
EXPECTED = '0b2b63b316af38c087731c17b4c5d80608d0d628b70f83d4fea21f76f35d90a1'
REAL = '--linux-openat2' in sys.argv
if REAL:
    sys.argv.remove('--linux-openat2')
    if sys.platform != 'linux' or platform.machine() != 'x86_64':
        raise SystemExit('NOTRUN: --linux-openat2 requires Linux x86_64')
spec = importlib.util.spec_from_file_location('canonical_disk_measure', SCANNER)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
BASE = '1 0 8:1 / / rw - ext4 /dev/model rw\n'


def schedules(scan, cleanup):
    """All order-preserving interleavings of two finite actors."""
    for slots in itertools.combinations(range(len(scan) + len(cleanup)), len(scan)):
        slots = set(slots)
        a, b = iter(scan), iter(cleanup)
        yield [next(a) if i in slots else next(b) for i in range(len(scan) + len(cleanup))]


def model(schedule, cooperative):
    """Design oracle only: shared exclusion around entire scan/cleanup phases.

    Blocked schedules are infeasible, not successful samples. A real launcher
    must separately bound lock admission inside its existing scan deadline.
    """
    held = None
    exists, listed, missing = True, False, False
    for event in schedule:
        actor, op = event
        participates = actor == 'scan' or cooperative
        if op == 'begin' and participates:
            if held is not None:
                return 'BLOCKED'
            held = actor
        elif op == 'end' and participates:
            if held != actor:
                raise AssertionError('invalid lock owner')
            held = None
        elif op == 'list':
            listed = exists
        elif op == 'reopen':
            missing = listed and not exists
        elif op == 'delete':
            exists = False
    return 'RETRY_MISSING' if missing else 'OK'


class CleanupControls(unittest.TestCase):
    def setUp(self):
        self.assertEqual(hashlib.sha256(SCANNER.read_bytes()).hexdigest(), EXPECTED)
        self.temp = tempfile.TemporaryDirectory(prefix='efs-disk-churn-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(os.path.realpath(self.temp.name))
        self.root = self.base / 'owned'
        self.root.mkdir()
        self.real_open = m.open_child
        def local_open(parent, name, flags):
            # Only ordinary native dirs/files in these fixtures. This adapter
            # provides no NO_XDEV/NO_SYMLINKS proof; negative errors are injected.
            return os.open(name, flags & ~m.O_PATH, dir_fd=parent)
        self.lookup = self.real_open if REAL else local_open

    def measure(self, lookup=None, roots=None):
        with patch.object(m, 'open_child', lookup or self.lookup):
            return m.measure(roots or [self.root], lambda: BASE)

    def unusable(self, result, rc, expected=75):
        self.assertEqual(rc, expected, result)
        self.assertEqual(result['status'], 'RETRY_MISSING' if expected == 75 else 'ERROR')
        self.assertNotIn('allocated_bytes', result)
        self.assertNotIn('per_root_bytes', result)

    def test_three_whole_scans_exhaust_on_distinct_cleanup_directories(self):
        # Each attempt gets a fresh directory, matching continued recursive
        # cleanup, not three retries of the same already absent leaf.
        attempts = []
        for i in range(3):
            directory = self.root / ('case-' + str(i))
            directory.mkdir()
            def deleting(parent, name, flags):
                if name == directory.name and not flags & m.O_PATH:
                    directory.rmdir()  # after metadata, before directory reopen
                return self.lookup(parent, name, flags)
            result, rc = self.measure(deleting)
            self.unusable(result, rc)
            self.assertEqual(result['operation'], 'openat2')
            attempts.append(result['path'])
        self.assertEqual(len(set(attempts)), 3)
        # After churn stops, a fresh whole scan succeeds; prior totals stay invalid.
        result, rc = self.measure()
        self.assertEqual(rc, 0, result)

    def test_cleanup_serialized_before_or_after_scan(self):
        directory = self.root / 'case'
        directory.mkdir()
        payload = directory / 'store'
        payload.write_bytes(b'x' * 8192)
        expected = sum(p.stat().st_blocks * 512 for p in (self.root, directory, payload))
        result, rc = self.measure()
        self.assertEqual((rc, result['allocated_bytes']), (0, expected))
        payload.unlink()
        directory.rmdir()
        result, rc = self.measure()
        self.assertEqual((rc, result['allocated_bytes']), (0, self.root.stat().st_blocks * 512))

    def test_reopen_enoent_can_hide_retained_data_not_just_deletion(self):
        directory = self.root / 'case'
        directory.mkdir()
        (directory / 'store').write_bytes(b'x' * 8192)
        retained = self.base / 'retained'
        def moving(parent, name, flags):
            if name == 'case' and not flags & m.O_PATH:
                directory.rename(retained)
            return self.lookup(parent, name, flags)
        result, rc = self.measure(moving)
        self.unusable(result, rc)
        self.assertEqual(result['operation'], 'openat2')
        self.assertEqual((retained / 'store').stat().st_size, 8192)
        # The missing pathname alone cannot prove blocks were freed.

    def test_directory_symlink_replacement_is_refused(self):
        directory = self.root / 'case'
        directory.mkdir()
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'secret').write_bytes(b'x' * 8192)
        def replacing(parent, name, flags):
            if name == 'case' and not flags & m.O_PATH:
                directory.rmdir()
                directory.symlink_to(outside, target_is_directory=True)
            return self.lookup(parent, name, flags)
        result, rc = self.measure(replacing)
        self.unusable(result, rc, 1)
        self.assertIn(result['errno'], (errno.ELOOP, errno.ENOTDIR))

    def test_missing_roots_and_ancestors_never_publish(self):
        for root in (self.root / 'missing', self.base / 'missing' / 'root'):
            result, rc = self.measure(roots=[root])
            self.unusable(result, rc)
            self.assertEqual(result['operation'], 'open-root')

    def test_reopen_permission_io_and_unsupported_never_publish(self):
        (self.root / 'case').mkdir()
        for number in (errno.EACCES, errno.EIO, errno.ENOSYS):
            with self.subTest(errno=number):
                def failing(parent, name, flags):
                    if name == 'case' and not flags & m.O_PATH:
                        raise OSError(number, 'injected negative control')
                    return self.lookup(parent, name, flags)
                result, rc = self.measure(failing)
                self.unusable(result, rc, 1)
                self.assertEqual(result['errno'], number)

    def test_mount_crossing_stays_kernel_exclusion_not_missing_tolerance(self):
        (self.root / 'case').mkdir()
        def boundary(parent, name, flags):
            if name == 'case':
                raise OSError(errno.EXDEV, 'injected boundary, not a real mount')
            return self.lookup(parent, name, flags)
        result, rc = self.measure(boundary)
        self.assertEqual(rc, 0, result)
        self.assertEqual(result['kernel_excluded_mounts'], [str(self.root / 'case')])
        self.assertEqual(result['vanished_entries'], 0)
        self.assertEqual(result['allocated_bytes'], self.root.stat().st_blocks * 512)


class CoordinationModel(unittest.TestCase):
    def test_exhaustive_phase_exclusion_and_nonparticipant_mutation(self):
        scan = [('scan', op) for op in ('begin', 'list', 'reopen', 'end')]
        cleanup = [('cleanup', op) for op in ('begin', 'delete', 'end')]
        cases = list(schedules(scan, cleanup))
        self.assertEqual(len(cases), 35)
        coordinated = [model(s, True) for s in cases]
        self.assertEqual(coordinated.count('OK'), 2)
        self.assertEqual(coordinated.count('BLOCKED'), 33)
        self.assertNotIn('RETRY_MISSING', coordinated)
        mutant = [model(s, False) for s in cases]
        self.assertIn('RETRY_MISSING', mutant)
        print('35 phase schedules: 2 feasible coordinated, 33 blocked; '
              f'nonparticipant mutation exposes {mutant.count("RETRY_MISSING")} races')


if __name__ == '__main__':
    print('Mode:', 'Linux openat2 + injected schedules; fake mount table' if REAL
          else 'LOCAL MODEL: native descriptors, openat2 adapter, fake mount table')
    unittest.main(verbosity=2)
