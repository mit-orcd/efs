#!/usr/bin/env python3
"""Unit test for ez_remote's NFS state reads: a stale handle (errno 116) is retried, a real exit is still
seen, and a read that never succeeds raises (the watcher then reports it, it does not hide it).

  python3 scripts/evidence/ez/test_ez_remote_state.py
"""
import errno, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ez_remote as R  # noqa: E402


def stale_then_ok(text, stale):
    calls = {'n': 0}
    real = Path.read_text

    def read_text(self, *a, **kw):
        if self.name == 'state.json':
            calls['n'] += 1
            if calls['n'] <= stale:
                raise OSError(errno.ESTALE, 'Stale file handle')
            return text
        return real(self, *a, **kw)
    return read_text, calls


class StateRetry(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / 'state.json').write_text('{}')

    def test_stale_handle_is_retried(self):
        text = json.dumps({'t': 1, 'procs': {}})
        read, calls = stale_then_ok(text, stale=3)
        with mock.patch.object(Path, 'read_text', read):
            st = R._nfs_read_json(self.d / 'state.json')
        self.assertEqual(st, {'t': 1, 'procs': {}})
        self.assertEqual(calls['n'], 4)

    def test_other_errors_are_not_retried(self):
        real = Path.read_text

        def denied(self, *a, **kw):
            if self.name == 'state.json':
                raise OSError(errno.EACCES, 'Permission denied')
            return real(self, *a, **kw)
        with mock.patch.object(Path, 'read_text', denied):
            with self.assertRaises(OSError) as cm:
                R._nfs_read_json(self.d / 'state.json', tries=5)
        self.assertEqual(cm.exception.errno, errno.EACCES)

    def test_never_readable_raises(self):
        read, calls = stale_then_ok('{}', stale=10**6)
        with mock.patch.object(Path, 'read_text', read):
            with self.assertRaises(OSError):
                R._nfs_read_json(self.d / 'state.json', tries=7)
        self.assertEqual(calls['n'], 7)


class WatcherSeesExit(unittest.TestCase):
    """RemoteProc.poll: a stale read returns 'still running' (None); a later read that holds the rc is a real exit."""

    def make(self, states):
        agent = mock.Mock()
        seq = iter(states)

        def st():
            v = next(seq)
            if isinstance(v, Exception):
                raise v
            return v
        agent.state.side_effect = st
        return R.RemoteProc(agent, 'p', 42)

    def test_stale_then_exit_is_seen(self):
        p = self.make([OSError(errno.ESTALE, 'Stale'),
                       {'procs': {'p': {'pid': 42, 'rc': 3}}}])
        self.assertIsNone(p.poll())
        self.assertEqual(p.poll(), 3)

    def test_running_is_not_exit(self):
        p = self.make([{'procs': {'p': {'pid': 42, 'rc': None}}}])
        self.assertIsNone(p.poll())


if __name__ == '__main__':
    unittest.main(verbosity=2)
