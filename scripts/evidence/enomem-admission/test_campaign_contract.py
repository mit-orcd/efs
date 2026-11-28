import copy, unittest
from campaign_contract import build_plan, build_identity, unit_argv, validate_runtime
from readiness import Refused

class ContractTests(unittest.TestCase):
    def plan(self):
        tools={name:'/usr/bin/'+name for name in ('make','cc','python','fusermount','supervisor','systemctl','systemd_run')}
        return build_plan('/private/job',[20001,20002,20003],tools)
    def test_fixed_topology_limits_and_normal_unmount(self):
        p=self.plan();argv=unit_argv(p,'a'*32,'/private/job/input/manifest.json')
        for text in ('MemoryMax=3221225472','RuntimeMaxSec=1200s','CPUQuota=200%','KillMode=control-group','Delegate=yes'):
            self.assertIn(text,argv)
        self.assertEqual(len(p['clients']),2);self.assertEqual(len(p['nodes']),3)
        self.assertTrue(all(cmd[-1]=='-f' for cmd in p['clients'].values()))
        self.assertTrue(all(cmd[1]=='-u' and len(cmd)==3 for cmd in p['normal_unmount']))
        self.assertFalse(p['execution_enabled'])
    def test_invalid_paths_ports_and_nonce_refused(self):
        p=self.plan()
        for ports in ([20001,20001,20003],[True,20002,20003],[80,20002,20003]):
            with self.assertRaises(Refused):build_plan(p['root'],ports,p['tools'])
        for root in ('relative','/','/private/../job'):
            with self.assertRaises(Refused):build_plan(root,p['ports'],p['tools'])
        with self.assertRaises(Refused):unit_argv(p,'wrong','/manifest')
    def test_build_identity_changes_with_source_and_tool_inputs(self):
        p=self.plan();i={'source_digest':'a'*64,'external_files':{'/usr/bin/cc':'b'*64}}
        initial=build_identity(p,i);i['source_digest']='c'*64
        self.assertNotEqual(initial,build_identity(p,i))
        initial=build_identity(p,i);i['external_files']['/usr/bin/cc']='d'*64
        self.assertNotEqual(initial,build_identity(p,i))
    def test_trace_policy_config_backend_and_phase_bind_build_identity(self):
        p=self.plan();inputs=dict(source_digest='a'*64,external_files={'/usr/bin/cc':'b'*64},qualification_trace=dict(backend='kernel',phase='discovery',runtime_policy={'name':'systemd-live-launch-control-v1'},config_sha256='c'*64))
        initial=build_identity(p,inputs)
        for key,value in [('backend','ptrace'),('phase','verify'),('runtime_policy',None),('config_sha256','d'*64)]:
            changed=copy.deepcopy(inputs);changed['qualification_trace'][key]=value
            self.assertNotEqual(initial,build_identity(p,changed))
    def test_runtime_replacement_and_limit_drift_refused(self):
        n='a'*32;u='efs-diag-'+n+'.service'
        row=dict(nonce=n,unit=u,invocation='b'*32,main_pid=123,control_group='/owned/'+u,
                 memory_max=3*1024**3,swap_max=0,cpu_quota_us=2000000,runtime_us=1200000000,
                 kill_mode='control-group',restart='no',delegated=True)
        self.assertEqual(validate_runtime(row,n),row)
        with self.assertRaises(Refused):validate_runtime(row,'invalid')
        for key,value in [('memory_max',2*1024**3),('main_pid',True),('runtime_us',2400000000),('unit','other'),('kill_mode','process'),('invocation','c'*32)]:
            changed=copy.deepcopy(row);changed[key]=value
            with self.assertRaises(Refused):validate_runtime(changed,n,row)
if __name__=='__main__':unittest.main()
