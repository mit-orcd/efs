#!/usr/bin/env python3
"""Regression controls for exact catalogue partitioning and observation."""
import contextlib
import importlib.util
import json
import io
import os
from pathlib import Path
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('batching', HERE/'catalogue_batches.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ROOT=HERE.parents[2]

class Batches(unittest.TestCase):
    def test_continuations_and_incomplete_refusal(self):
        self.assertEqual(m.commands('one \\\ntwo\n\nthree\n'), ['one \\\ntwo','three'])
        with self.assertRaises(ValueError): m.commands('one \\')

    def test_exact_once_deterministic_and_large_fixtures_alone(self):
        cmds=['echo '+str(i) for i in range(817)]
        for i,n in zip((741,742,743),(3,4,5)):cmds[i]='python3 tests/test_e3_catchup.py '+str(n)
        budgets={c:40 for c in cmds[700:]}
        plan=m.partition(cmds,budgets)
        self.assertEqual(plan,m.partition(cmds,budgets))
        self.assertEqual([i for b in plan for i in b],list(range(817)))
        for i in (741,742,743):self.assertIn([i],plan)
        for b in plan:self.assertLessEqual(len(b),96)

    def test_real_canonical_scheduler_failure_and_markers(self):
        block=m.scheduler(ROOT)
        cmds=['echo pass','echo pass','echo SKIP: unavailable','echo failed; exit 7']
        ids=[11,12,13,14]
        with tempfile.TemporaryDirectory(prefix='efs-batch-control-') as td:
            root=Path(td); out=root/'out';out.mkdir();(root/'cmds.txt').write_text('\n'.join(cmds)+'\n')
            previous=Path.cwd(); oldenv=os.environ.copy()
            try:
                os.chdir(root);os.environ.update(EFS_TEST_JOBS='2',TMPDIR=str(root/'scratch'))
                rc=m.observed_scheduler(block,cmds,ids,out)
            finally:os.chdir(previous);os.environ.clear();os.environ.update(oldenv)
            self.assertEqual(rc,1)
            rows=[json.loads((out/('command-%04d.json'%i)).read_text()) for i in ids]
            self.assertEqual([r['id'] for r in rows],ids)
            self.assertEqual([r['exit'] for r in rows],[0,0,0,7])
            self.assertEqual(rows[2]['markers'],['SKIP: unavailable'])
            self.assertIn('TOTAL 4 FAIL 1 NOTRUN 1 STATUS FAIL',(root/'summary.txt').read_text())
            captured=(out/'command-0014.log').read_bytes()
            self.assertEqual(captured.decode().splitlines()[-1],'failed')
            self.assertEqual(rows[3]['output_sha256'],m.digest(captured))

    def test_connection_helper_does_not_ignore_test_or_unknown_process(self):
        uid=42; init='0::/user.slice/user-42.slice/user@42.service/init.scope'
        session='0::/user.slice/user-42.slice/session-123.scope'
        owned='0::/user.slice/user-42.slice/user@42.service/app.slice/efs-four-timeouts-batch.service'
        self.assertTrue(m.connection_helper('(sd-pam)','(sd-pam) ',init,uid))
        self.assertTrue(m.connection_helper('sshd-session','sshd-session: user@notty ',session,uid,user='user'))
        self.assertFalse(m.connection_helper('(sd-pam)','(sd-pam) ',owned,uid))
        self.assertFalse(m.connection_helper('sshd-session','sshd-session: user@notty ',owned,uid,user='user'))
        self.assertTrue(m.connection_helper('sshd-session','sshd-session: user  ',session,uid,user='user'))
        self.assertFalse(m.connection_helper('sshd-session','sshd-session: other  ',session,uid,user='user'))
        self.assertFalse(m.connection_helper('sshd-session','sshd-session: user /tmp/fixture',session,uid,user='user'))
        self.assertFalse(m.connection_helper('efsd','efsd ',session,uid))
        self.assertFalse(m.connection_helper('(sd-pam)','(sd-pam) ',init,43))

    def test_failed_completed_unit_can_close_without_hiding_failure(self):
        group='/user.slice/user-42.slice/user@42.service/app.slice/efs-four-timeouts-20261122-batch-123abcdef-001.service'
        for state in ('inactive','failed'):
            value='MainPID=0\nActiveState='+state+'\nControlGroup='+group+'\n'
            self.assertTrue(m.quiescent_unit(value,lambda _:''))
            self.assertFalse(m.quiescent_unit(value,lambda _:'123\n'))
        self.assertFalse(m.quiescent_unit('MainPID=0\nActiveState=deactivating\nControlGroup=\n'))
        self.assertFalse(m.quiescent_unit('MainPID=1\nActiveState=failed\nControlGroup=\n'))
        self.assertFalse(m.quiescent_unit('MainPID=0\nActiveState=failed\n'))

    def test_source_mutation_refused(self):
        import hashlib
        with tempfile.TemporaryDirectory(prefix='efs-batch-source-') as td:
            root=Path(td);(root/'x').write_bytes(b'x')
            manifest={'files':[{'path':'x','mode':'100644','blob':hashlib.sha1(b'blob 1\0x').hexdigest()}]}
            m.verify_source(root,manifest);(root/'x').write_bytes(b'y')
            with self.assertRaisesRegex(ValueError,'tracked source changed'):m.verify_source(root,manifest)

    def test_closure_followup_cannot_override_test_or_guard_failure(self):
        with tempfile.TemporaryDirectory(prefix='efs-batch-followup-') as td:
            root=Path(td);dest=root/'batch-000';dest.mkdir()
            m.save(root/'plan.json',{'source':'abc','source_commit':'abc','catalogue_sha256':'x',
                   'scope':'batched','commands':[{}],'batches':[[0]]})
            for exitcode,guards,expected in [(0,[],'BATCHED_COMPLETE'),(7,[],'FAIL_OR_INCOMPLETE'),(0,['guard'],'FAIL_OR_INCOMPLETE')]:
                row={'batch':0,'ids':[0],'source':'abc','verdict':'FAIL_OR_INCOMPLETE','exit':exitcode,
                     'guard_failures':guards,'summary':'TOTAL 1 FAIL 0 NOTRUN 0 STATUS PASS (1s)',
                     'records':[{'id':0,'status':'PASS' if not exitcode else 'FAIL'}]}
                m.save(dest/'result.json',row)
                m.save(dest/'closure-followup.json',{'closed':True,'original_sha256':m.digest((dest/'result.json').read_bytes())})
                with contextlib.redirect_stdout(io.StringIO()):m.summarize(root)
                self.assertEqual(json.loads((root/'aggregate.json').read_text())['verdict'],expected)
                self.assertEqual(json.loads((dest/'result.json').read_text()),row)

    def test_aggregate_missing_or_duplicate_never_complete(self):
        with tempfile.TemporaryDirectory(prefix='efs-batch-aggregate-') as td:
            root=Path(td)
            plan={'source':'abc','source_commit':'abc','catalogue_sha256':'x','scope':'batched',
                  'commands':[{},{}],'batches':[[0],[1]]}
            m.save(root/'plan.json',plan)
            with contextlib.redirect_stdout(io.StringIO()):m.summarize(root)
            self.assertEqual(json.loads((root/'aggregate.json').read_text())['omitted_ids'],[0,1])
            for i in range(2):
                out=root/('batch-%03d'%i);out.mkdir()
                m.save(out/'result.json',{'batch':i,'ids':[i],'source':'abc','verdict':'BATCH_COMPLETE',
                                       'records':[{'id':0,'status':'PASS'}]})
            with contextlib.redirect_stdout(io.StringIO()):m.summarize(root)
            result=json.loads((root/'aggregate.json').read_text())
            self.assertEqual(result['verdict'],'FAIL_OR_INCOMPLETE')
            self.assertEqual(result['duplicate_ids'],[0]);self.assertEqual(result['omitted_ids'],[1])

if __name__=='__main__':unittest.main()
