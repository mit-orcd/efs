"""Fail-closed unit preflight controls; no real service mutation."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, mock_open
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/soak'))
from diagnostic_containment import validate_snapshot, verify_current, UNIT_PROPERTIES

class ContainmentTests(unittest.TestCase):
    def setUp(self):
        self.identity='mac-continuous-diagnostic-native-test'
        self.unit='efs-continuous-diagnostic-native-test-coverage.service'
        self.m=dict(identity=self.identity,units={'efs1':{'coverage':self.unit}})
        self.p=dict(Id=self.unit,ActiveState='active',ControlGroup='/system.slice/'+self.unit,
                    KillMode='control-group',SendSIGKILL='yes',TimeoutStopUSec='45s',
                    RuntimeMaxUSec='25min',MemoryMax='262144000',Restart='no')
        self.membership='0::'+self.p['ControlGroup']+'\n'

    def test_exact_containment(self):
        r=validate_snapshot(self.m,self.p,self.membership)
        self.assertEqual(r['runtime_seconds'],1500)
        self.assertIn('RuntimeMaxSec=1500s',UNIT_PROPERTIES)
        self.assertIn('not established',r['scope'])

    def test_each_property_and_identity_refuses(self):
        for key in self.p:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_snapshot(self.m,dict(self.p,**{key:'wrong'}),self.membership)
        for change in ({'identity':'mac-continuous-normal'}, {'units':{'efs1':{'coverage':'unrelated.service'}}}):
            with self.assertRaises(ValueError):
                validate_snapshot(dict(self.m,**change),self.p,self.membership)
        for membership in ('', '0::/\n', self.membership+'1:cpu:/x\n',
                           self.membership.rstrip()+'/child\n'):
            with self.assertRaises(ValueError):validate_snapshot(self.m,self.p,membership)

    def test_query_and_membership_adapter(self):
        text='\n'.join(k+'='+v for k,v in self.p.items())+'\n'
        with patch('diagnostic_containment.subprocess.run', return_value=SimpleNamespace(stdout=text)) as run, patch('pathlib.Path.open', mock_open(read_data=self.membership)):
            self.assertEqual(verify_current(self.m)['unit'],self.unit)
            self.assertEqual(run.call_args.args[0][:3],['systemctl','show',self.unit])
            self.assertEqual(run.call_args.kwargs['timeout'],2)
        for invalid in (text+'Id='+self.unit+'\n', 'x'*8193, 'bad-line'):
            with patch('diagnostic_containment.subprocess.run', return_value=SimpleNamespace(stdout=invalid)):
                with self.assertRaises(ValueError):verify_current(self.m)

    def test_invalid_identity_never_queries_systemd(self):
        with patch('diagnostic_containment.subprocess.run') as run:
            with self.assertRaises(ValueError):verify_current({'identity':'other'})
            run.assert_not_called()

if __name__=='__main__':unittest.main()
