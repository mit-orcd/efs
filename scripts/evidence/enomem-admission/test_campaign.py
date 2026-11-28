import copy,unittest
from campaign import Campaign
from campaign_contract import build_plan, unit_argv, digest, COMPONENTS
from readiness import LIMITS

class FixtureDriver:
    """No processes, mounts, services, signals or host resources are created."""
    def __init__(self,plan):
        self.plan=plan;self.calls=[];self.fail=None;self.revoked=False;self.nonce='a'*32
        self.row=dict(nonce=self.nonce,unit='efs-diag-'+self.nonce+'.service',invocation='b'*32,
            main_pid=123,control_group='/owned/efs-diag-'+self.nonce+'.service',memory_max=3*1024**3,
            swap_max=0,cpu_quota_us=2000000,runtime_us=1200000000,kill_mode='control-group',restart='no',delegated=True)
        self.roles=[];self.finished=False
    def call(self,name):
        self.calls.append(name)
        if name==self.fail:raise ValueError(name)
    def close_preflight(self):self.call('close preflight')
    def input_identity(self):self.call('inputs');return 'c'*64
    def preflight(self,*a):self.call('preflight')
    def claim(self,n,g):self.call('claim');self.g=g
    def lease(self):
        self.call('lease');return dict(nonce=self.nonce,grant_digest=self.g,allow_write=not self.revoked,valid_until=150)
    def owner_check(self):self.call('owner')
    def runtime(self):self.call('runtime');return copy.deepcopy(self.row)
    def create_hierarchy(self):self.call('hierarchy')
    def verify_hierarchy(self):self.call('verify hierarchy')
    def accounting(self):self.call('account');return {n:1 for n in COMPONENTS}
    def inventory_safe(self):self.call('inventory');return True
    def prepare_build(self):self.call('stage')
    def verify_build(self):self.call('verify build')
    def spawn(self,r,*a):self.call('spawn '+r);self.roles.append(r);return r
    def identity(self,child):return child
    def poll(self,child):return 0 if child in ('build','workload') else None
    def ready(self,r):
        self.call('ready '+r)
        return {'path':self.plan['mounts'][int(r[-1])-1],'mount_id':int(r[-1]),'producer':r} if r.startswith('client') else True
    def verify_cluster(self):self.call('cluster');return True
    def workload_result(self):self.call('result');return True
    def stop_roles(self,*a):self.call('stop workload')
    def normal_unmount(self,r,*a):self.call('unmount '+r);return True
    def collect_captures(self,*a):self.call('captures');return True
    def stop_all(self,*a):self.call('stop all')
    def retirement(self,*a):
        self.call('retirement');self.release_handles();return {'pending_outer':True,'descendants_stopped':True}
    def release_handles(self):self.call('release')

class CampaignTests(unittest.TestCase):
    def fixture(self):
        p=build_plan('/private/job',[20001,20002,20003],dict(make='/usr/bin/make',cc='/usr/bin/gcc',python='/usr/bin/python3',fusermount='/usr/bin/fusermount3',supervisor='/frozen/supervisor.py',systemctl='/usr/bin/systemctl',systemd_run='/usr/bin/systemd-run'))
        d=FixtureDriver(p);g=dict(state='GRANTED_EXCLUSIVE_DIAGNOSTIC_SLOT',identity={'plan_digest':digest(p),'inputs_digest':'c'*64},
            limits=dict(LIMITS),topology={'nodes':3,'mounts':2,'bind':'127.0.0.1','transport':'tcp'},not_before=90,start_not_after=110,nonce=d.nonce)
        d.g=digest(g)
        return p,d,g
    def run_campaign(self,d,p,g):return Campaign(p,g,d,clock=lambda:1,wall=lambda:100,sleep=lambda _:None).run()
    def test_full_lifecycle_order(self):
        p,d,g=self.fixture();r=self.run_campaign(d,p,g)
        self.assertEqual(r['verdict'],'PENDING_OUTER_RETIREMENT',r);self.assertFalse(r['closure']);self.assertFalse(r['payload_pruned'])
        actions=[x for x in d.calls if x.startswith(('spawn','unmount')) or x in ('captures','stop all','release')]
        self.assertEqual(actions,['spawn build','spawn node1','spawn node2','spawn node3','spawn client1','spawn client2','spawn workload','unmount client2','unmount client1','captures','stop all','release'])
    def test_failures_preserved_at_every_boundary(self):
        for phase in ('preflight','stage','verify build','spawn node1','ready node2','cluster','ready client1','spawn client2','result','captures','unmount client2','stop all','retirement','release'):
            with self.subTest(phase=phase):
                p,d,g=self.fixture();d.fail=phase;r=self.run_campaign(d,p,g)
                self.assertNotEqual(r['verdict'],'PASS');self.assertFalse(r['payload_pruned'])
                if phase!='preflight':self.assertIn('stop all',d.calls)
    def test_expired_or_replaced_runtime_never_spawns(self):
        for key,value in [('memory_max',2*1024**3),('runtime_us',2400000000),('unit','other.service'),('kill_mode','process')]:
            p,d,g=self.fixture();d.row[key]=value
            self.assertNotEqual(self.run_campaign(d,p,g)['verdict'],'PASS');self.assertFalse(d.roles)
    def test_revoked_between_build_and_nodes(self):
        p,d,g=self.fixture()
        def verify():d.revoked=True
        d.verify_build=verify;r=self.run_campaign(d,p,g)
        self.assertEqual(d.roles,['build']);self.assertEqual(r['verdict'],'FAIL')
    def test_partial_mount_still_gets_cleanup(self):
        p,d,g=self.fixture();d.fail='ready client2';r=self.run_campaign(d,p,g)
        self.assertIn('unmount client2',d.calls);self.assertNotEqual(r['verdict'],'PASS')
    def test_false_closure_receipt_blocked(self):
        p,d,g=self.fixture();d.retirement=lambda *args:{'complete':True}
        r=self.run_campaign(d,p,g);self.assertEqual(r['verdict'],'CLEANUP_BLOCKED');self.assertNotIn('release',d.calls)
    def test_topology_and_systemd_envelope(self):
        p,d,g=self.fixture();argv=unit_argv(p,d.nonce,'/private/job/input/manifest.json')
        for text in ('MemoryMax=3221225472','RuntimeMaxSec=1200s','CPUQuota=200%','KillMode=control-group','Delegate=yes'):self.assertIn(text,argv)
        self.assertEqual(len(p['clients']),2);self.assertEqual(len(p['nodes']),3)
        self.assertTrue(all(cmd[-1]=='-f' for cmd in p['clients'].values()))
        self.assertTrue(all(cmd[1]=='-u' and len(cmd)==3 for cmd in p['normal_unmount']))
        self.assertFalse(p['execution_enabled'])
    def test_missing_accounting_component_blocks_build(self):
        p,d,g=self.fixture();d.accounting=lambda:{'stores':0}
        r=self.run_campaign(d,p,g);self.assertFalse(d.roles);self.assertNotEqual(r['verdict'],'PASS')
    def test_semantic_workload_failure_preserved(self):
        p,d,g=self.fixture();d.workload_result=lambda:False
        r=self.run_campaign(d,p,g);self.assertEqual(r['verdict'],'FAIL');self.assertFalse(r['closure'])
    def test_inner_success_is_pending_until_external_unit_retirement(self):
        p,d,g=self.fixture();d.retirement=lambda *args:{'pending_outer':True,'descendants_stopped':True}
        r=self.run_campaign(d,p,g)
        self.assertEqual(r['verdict'],'PENDING_OUTER_RETIREMENT');self.assertEqual(r['workload_verdict'],'PASS');self.assertFalse(r['closure'])
        self.assertNotEqual(r['verdict'],'PASS')
    def test_grant_expiring_during_preflight_never_claims(self):
        p,d,g=self.fixture();now=[100]
        d.preflight=lambda *args:now.__setitem__(0,111)
        r=Campaign(p,g,d,clock=lambda:1,wall=lambda:now[0]).run()
        self.assertNotIn('claim',d.calls);self.assertFalse(d.roles)
        self.assertEqual(r['verdict'],'NOTRUN')
    def test_revoked_or_expired_lease_never_claims(self):
        for expired in (False,True):
            p,d,g=self.fixture()
            d.lease=lambda:dict(nonce=d.nonce,grant_digest=digest(g),allow_write=expired,valid_until=99 if expired else 150)
            r=self.run_campaign(d,p,g)
            self.assertNotIn('claim',d.calls);self.assertNotIn('hierarchy',d.calls)
            self.assertEqual(r['verdict'],'NOTRUN')
    def test_revocation_after_claim_prevents_hierarchy_creation(self):
        p,d,g=self.fixture();claim=d.claim
        def revoke(*args):claim(*args);d.revoked=True
        d.claim=revoke;r=self.run_campaign(d,p,g)
        self.assertNotIn('hierarchy',d.calls);self.assertFalse(d.roles)
        self.assertIn('stop all',d.calls);self.assertNotEqual(r['verdict'],'PASS')
    def test_incomplete_inventory_never_stages_or_spawns(self):
        p,d,g=self.fixture();d.inventory_safe=lambda:False
        r=self.run_campaign(d,p,g)
        self.assertNotIn('stage',d.calls);self.assertFalse(d.roles)
        self.assertTrue(any('inventory' in error for error in r['errors']))
    def test_boolean_closure_shortcut_never_accepts_inner_result(self):
        p,d,g=self.fixture()
        d.retirement=lambda *args:{n:True for n in ('owner_matches','unit_retired','all_cgroups_empty','all_namespaces_visible','no_mounts','no_user_references','ports_free','allocation_complete')}
        r=self.run_campaign(d,p,g)
        self.assertEqual(r['verdict'],'CLEANUP_BLOCKED');self.assertFalse(r['closure'])
    def test_real_inner_result_matches_integrated_outer_validator(self):
        from retirement import validate_retirement,finalize
        from readiness import Refused
        for fail in (None,'spawn client2','stop all'):
            p,d,g=self.fixture();d.fail=fail;inner=self.run_campaign(d,p,g)
            before=d.row;path=before['control_group']
            after=dict(unit=before['unit'],invocation=before['invocation'],control_group=path,
                       main_pid=0,active_state='inactive',cgroups={path:[]})
            obs=dict(nonce=d.nonce,owner_digest_before='c'*64,owner_digest_after='c'*64,
                     root_identity_before=[1,2],root_identity_after=[1,2],namespace_inventory_complete=True,
                     user_inventory_complete=True,mounts=[],references=[],ports_free=True,
                     allocation_bytes=0,allocation_complete=True)
            receipt=validate_retirement(before,after,obs,d.nonce)
            self.assertEqual(finalize(inner,receipt)['verdict'],'PASS' if fail is None else 'FAIL')
            receipt['unit']['invocation']='d'*32
            with self.assertRaises(Refused):finalize(inner,receipt)
    def test_revocation_during_snapshot_blocks_next_spawn(self):
        p,d,g=self.fixture();calls=0
        def snapshot():
            nonlocal calls
            calls+=1
            if calls==2:d.revoked=True
            return True
        d.inventory_safe=snapshot;r=self.run_campaign(d,p,g)
        self.assertEqual(d.roles,[]);self.assertEqual(r['verdict'],'FAIL')

if __name__=='__main__':unittest.main()
