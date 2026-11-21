#!/usr/bin/env python3
import errno
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('probe',Path(__file__).resolve().parents[1]/'scripts/soak/symlink_failure_on_mount.py')
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


def scratch_dir():
    """The EFS limit is 4095 target bytes; XFS stores only 1024. Use /dev/shm (tmpfs) when TMPDIR cannot hold one."""
    with tempfile.TemporaryDirectory() as d:
        try:os.symlink('x'*4095,Path(d)/'l');return None
        except OSError as e:
            if e.errno!=errno.ENAMETOOLONG or not os.path.isdir('/dev/shm'):return None
    return '/dev/shm'


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=scratch_dir());self.addCleanup(self.tmp.cleanup)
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


spec=importlib.util.spec_from_file_location('cross_probe',Path(__file__).resolve().parents[1]/'scripts/soak/symlink_crossgroup_on_mount.py')
cross=importlib.util.module_from_spec(spec);spec.loader.exec_module(cross)

class CrossProbeTest(unittest.TestCase):
    setUp=ProbeTest.setUp
    def test_names_match_production_lanes(self):
        root=Path(__file__).resolve().parents[1]
        p=self.root/'lane.c';p.write_text('#include "efs/kv_key.h"\n#include <stdio.h>\nint main(int argc,char **argv){for(int i=1;i<argc;i++)printf("%u\\n",efs_kv_dir_lane(argv[i]));}\n')
        subprocess.run(['cc','-I'+str(root/'include'),str(p),str(root/'src/kv/kv_key.c'),'-o',str(self.root/'lane')],check=True)
        chosen=cross.names();actual=subprocess.check_output([str(self.root/'lane')]+chosen,text=True).splitlines()
        self.assertEqual([int(x) for x in actual],[cross.lane(x) for x in chosen])
        self.assertEqual(len(set(actual)),1);self.assertEqual(int(actual[0])%2,1)

    def test_ambiguous_admin_reply_is_not_retried(self):
        with patch.object(cross.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')) as admin,patch.object(cross.os,'symlink') as create:
            result=cross.run(self.root)
        self.assertEqual(result['verdict'],'PROBE_ERROR');self.assertEqual(admin.call_count,1);create.assert_not_called()

    def test_guard_refusal(self):
        (self.root/'lease.json').write_text('{"allow_write":true,"valid_until":0}')
        with patch.object(cross.subprocess,'run') as admin:
            self.assertEqual(cross.run(self.root)['verdict'],'PROBE_ERROR');admin.assert_not_called()

    def test_both_paths_and_cleanup(self):
        targets={};original=os.symlink
        def create(target,path):targets[path.name]=target;original('placeholder',path)
        def row(path):
            parent=(self.root/'mount-a/soak-symlink-crossgroup').stat().st_ino
            return SimpleNamespace(st_ino=parent^1,st_size=len(targets[path.name]))
        with patch.object(cross.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='raft-dir status=0 rc=0')) as admin,patch.object(cross.os,'symlink',create),patch.object(cross.os,'readlink',side_effect=lambda p:targets[p.name]),patch.object(cross.os,'lstat',side_effect=row):
            result=cross.run(self.root)
        self.assertEqual(result['verdict'],'PASS',result);self.assertEqual(result['targets_passed'],2)
        self.assertEqual([c.args[0][-1] for c in admin.call_args_list],['begin','finish'])
        self.assertFalse((self.root/'mount-a/soak-symlink-crossgroup').exists())


if __name__=='__main__':unittest.main()
