#!/usr/bin/env python3
import errno
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('probe',Path(__file__).resolve().parents[1]/'scripts/soak/symlink_failure_on_mount.py')
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'mount-a').mkdir()
        (self.root/'mount-b').symlink_to(self.root/'mount-a',target_is_directory=True)
        (self.root/'lease.json').write_text(json.dumps(dict(allow_write=True,valid_until=time.time()+90)))

    def test_denied_lease_never_creates(self):
        (self.root/'lease.json').write_text('{"allow_write":true,"valid_until":0}')
        with patch.object(probe.os,'symlink') as create:
            self.assertEqual(probe.run(self.root)['verdict'],'PROBE_ERROR')
            create.assert_not_called()

    def test_missing_hook_is_not_success(self):
        self.assertEqual(probe.run(self.root)['verdict'],'PROBE_ERROR')
        self.assertFalse((self.root/'mount-a/soak-symlink-fault').is_symlink())

    def test_known_failure_is_labelled_separately(self):
        original=os.symlink;calls=[]
        def injected(target,path):
            calls.append(path)
            if len(calls)==1:
                (self.root/'symlink-target.refuse').unlink()
                path.touch()
                raise OSError(probe.errno.EBUSY,'injected')
            original(target,path)
        with patch.object(probe.os,'symlink',injected),patch.object(probe.os,'lstat',return_value=SimpleNamespace(st_mode=stat.S_IFLNK,st_size=0)):
            result=probe.run(self.root)
        self.assertEqual(result['verdict'],'KNOWN_PARTIAL_CREATE_REPRODUCED')
        self.assertTrue(result['fresh_create_after_cleanup_verified'])
        self.assertEqual(len(calls),2)
        self.assertEqual(json.loads((self.root/'coverage.json').read_text()),result)
        self.assertFalse((self.root/'mount-a/soak-symlink-fault').is_symlink())


spec=importlib.util.spec_from_file_location('atomic_probe',Path(__file__).resolve().parents[1]/'scripts/soak/symlink_atomic_on_mount.py')
atomic=importlib.util.module_from_spec(spec);spec.loader.exec_module(atomic)

class AtomicProbeTest(ProbeTest):
    @unittest.skipIf(sys.platform == "darwin", "APFS target limit is below the EFS 4095-byte limit; run this probe test on Linux")
    def test_atomic_refusal_and_targets(self):
        original=os.symlink;calls=[]
        def injected(target,path):
            calls.append(path)
            if len(calls)==1:
                (self.root/'symlink-create.refuse').unlink()
                raise OSError(errno.EBUSY,'injected')
            original(target,path)
        with patch.object(atomic.os,'symlink',injected):
            result=atomic.run(self.root)
        self.assertEqual(result['verdict'],'PASS',result)
        self.assertTrue(result['refusal_left_no_entry'])
        self.assertEqual(result['targets_passed'],4)
        self.assertEqual(result['targets_attempted'],4)
        self.assertEqual(len(calls),5)
        self.assertFalse((self.root/'mount-a/soak-symlink-alias').is_symlink())

    def test_atomic_missing_hook_fails(self):
        self.assertEqual(atomic.run(self.root)['verdict'],'PROBE_ERROR')
        self.assertFalse((self.root/'mount-a/soak-symlink-fault').is_symlink())

    def test_atomic_denied_lease_never_creates(self):
        (self.root/'lease.json').write_text('{"allow_write":true,"valid_until":0}')
        with patch.object(atomic.os,'symlink') as create:
            self.assertEqual(atomic.run(self.root)['verdict'],'PROBE_ERROR')
            create.assert_not_called()


spec=importlib.util.spec_from_file_location('replay_probe',Path(__file__).resolve().parents[1]/'scripts/soak/symlink_replay_on_mount.py')
replay=importlib.util.module_from_spec(spec);spec.loader.exec_module(replay)

class ReplayProbeTest(unittest.TestCase):
    setUp=ProbeTest.setUp
    def proof(self):
        return ''.join(f'test-create-retry: stage={i} seq=17 ino=42 identical=1\n' for i in range(3))

    def test_proof_requires_all_stages_and_same_identity(self):
        self.assertEqual(replay.replay_proof(self.proof())['stages'],[0,1,2])
        for bad in ('',self.proof().splitlines()[0],self.proof()+self.proof(),self.proof().replace('stage=1 seq=17','stage=1 seq=18'),self.proof().replace('stage=2 seq=17 ino=42','stage=2 seq=17 ino=43')):
            with self.assertRaises(AssertionError):replay.replay_proof(bad)

    def test_replay_target_and_fresh_identity(self):
        (self.root/'client-a.log').write_text(self.proof())
        result=replay.run(self.root)
        self.assertEqual(result['verdict'],'PASS',result)
        self.assertEqual(result['fresh_identity_errno'],errno.EEXIST)
        self.assertTrue(result['hardlink_survived_unlink'])
        self.assertFalse((self.root/'mount-a/w58-live-retry').is_symlink())
        self.assertFalse((self.root/'mount-a/soak-symlink-replay-alias').is_symlink())

    def test_denied_lease(self):
        (self.root/'lease.json').write_text('{"allow_write":true,"valid_until":0}')
        with patch.object(replay.os,'symlink') as create:
            self.assertEqual(replay.run(self.root)['verdict'],'PROBE_ERROR')
            create.assert_not_called()

    def test_missing_hook_fails_and_cleans(self):
        with patch.object(replay.time,'monotonic',side_effect=[0,3]):
            self.assertEqual(replay.run(self.root)['verdict'],'PROBE_ERROR')
        self.assertFalse((self.root/'mount-a/w58-live-retry').is_symlink())


if __name__=='__main__':unittest.main()
