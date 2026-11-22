"""Names-mode launch wiring controls; systemd membership is simulated."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/soak'))
from prepare_continuous import manifest, validate_diagnostic, HARNESSES
from start_continuous import command
from continuous_coverage import step, save, CoverageStop
from diagnostic_containment import UNIT_PROPERTIES

class NamesLaunchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.build=dict(source='a'*40,hashes={k:'b'*64 for k in ('efsd','efs-fuse','efs-mgmt')},fault_scope='none; normal binaries')
        self.m=manifest(self.build,'mac-continuous-diagnostic-names-test','/data1/efs/evidence/build',diagnostic='names-phase-only')
        self.m.update(remote_root=str(self.root),start=time.time()-1)
        save(self.root/'run.json',self.m)
        save(self.root/'lease.json',dict(allow_write=True,valid_until=time.time()+60))
        self.env=patch.dict(os.environ,{},clear=True);self.env.start();self.addCleanup(self.env.stop)

    def runner(self,cmd,**kw):
        self.assertTrue(kw['allow_continue']())
        self.assertEqual(kw['timeout'],1200)
        self.assertEqual(cmd[-6:-2],['--suite','all','--jobs','1'])
        self.assertNotIn('--filter',cmd)
        Path(cmd[-1]).write_text('# select\tnames_crazy_dirs\n# select\tother\ntest\tresult\tdetail\nnames_crazy_dirs\tFAIL\ttimeout after 15s\nother\tPASS\t\n# complete\n')
        return 1

    def test_properties_and_normal_isolation(self):
        validate_diagnostic(self.m)
        self.assertTrue({'names_phase_only.py','diagnostic_lease.py','diagnostic_containment.py'}<=set(HARNESSES))
        for host,units in self.m['units'].items():
            for name in units:
                argv=command(self.m,host,name)
                for prop in UNIT_PROPERTIES:self.assertEqual(prop in argv,name=='coverage')
                self.assertIn('MemoryMax='+('512M' if name=='node' else '250M'),argv)
        normal=manifest(self.build,'mac-continuous-normal-test','/data1/efs/evidence/build')
        self.assertFalse(any(p in command(normal,'efs1','coverage') for p in UNIT_PROPERTIES))
        self.m['diagnostic']['rounds']=2
        with self.assertRaises(ValueError):validate_diagnostic(self.m)

    def test_full_denominator_and_one_round(self):
        with patch('diagnostic_containment.verify_current',return_value={'unit':'simulated'}):
            state=step(self.root,self.m,time.time(),self.runner)
        self.assertEqual(state['state'],'COMPLETE_WITH_ISSUES')
        self.assertEqual(state['totals'],{'FAIL':1,'PASS':1})
        self.assertEqual(state['last_receipt']['selected'],2)
        self.assertEqual(state['last_receipt']['names_phase']['case_verdict'][0],'FAIL')
        self.assertEqual(step(self.root,self.m,time.time(),self.runner)['state'],'DRAINED')

    def test_containment_or_lease_refusal_never_runs(self):
        for kind in ('containment','manifest'):
            with self.subTest(kind=kind):
                (self.root/'coverage-state.json').unlink(missing_ok=True)
                save(self.root/'run.json',self.m if kind=='containment' else dict(self.m,source='c'*40))
                with patch('diagnostic_containment.verify_current',side_effect=ValueError('wrong cgroup')), patch.object(self,'runner') as runner:
                    state=step(self.root,self.m,time.time(),runner)
                    runner.assert_not_called()
                self.assertEqual(state['state'],'HALTED_HARNESS')
                self.assertFalse(state['totals'])

    def test_revocation_preserves_incomplete_verdict(self):
        def revoked(cmd,**kw):
            save(self.root/'lease.json',dict(allow_write=False,valid_until=0))
            self.assertFalse(kw['allow_continue']())
            raise CoverageStop('lease revoked')
        with patch('diagnostic_containment.verify_current',return_value={'unit':'simulated'}):
            state=step(self.root,self.m,time.time(),revoked)
        self.assertEqual(state['state'],'HALTED_HARNESS')
        self.assertEqual(state['rounds'],0)
        self.assertFalse(state['totals'])
        self.assertFalse(list(self.root.glob('*.tsv*')))
        self.assertIn('names_phase',state['last_receipt'])

if __name__=='__main__':unittest.main()
