import copy,unittest
from campaign_contract import validate_runtime
from retirement import validate_retirement,finalize
from readiness import Refused
class RetirementTests(unittest.TestCase):
 def fixture(self):
  nonce='a'*32;unit='efs-diag-'+nonce+'.service';path='/owned/'+unit
  before=dict(nonce=nonce,unit=unit,invocation='b'*32,main_pid=123,control_group=path,
   memory_max=3*1024**3,swap_max=0,cpu_quota_us=2000000,runtime_us=1200000000,kill_mode='control-group',restart='no',delegated=True)
  after=dict(unit=unit,invocation='b'*32,control_group=path,main_pid=0,active_state='inactive',cgroups={path:[],path+'/client1':[]})
  obs=dict(nonce=nonce,owner_digest_before='c'*64,owner_digest_after='c'*64,root_identity_before=[1,2],root_identity_after=[1,2],namespace_inventory_complete=True,user_inventory_complete=True,mounts=[],references=[],ports_free=True,allocation_bytes=0,allocation_complete=True)
  return before,after,obs,nonce
 def test_retired_retained_not_pruned(self):
  r=validate_retirement(*self.fixture());self.assertTrue(r['complete']);self.assertFalse(r['payload_pruned'])
 def test_live_replaced_or_unknown_unit_refused(self):
  b,a,o,n=self.fixture()
  for key,value in [('main_pid',123),('invocation','d'*32),('active_state','active'),('cgroups',{}),('cgroups',{'/foreign':[]})]:
   x=copy.deepcopy(a);x[key]=value
   with self.assertRaises(Refused):validate_retirement(b,x,o,n)
 def test_every_visibility_and_ownership_gate_required(self):
  b,a,o,n=self.fixture()
  for key,value in [('namespace_inventory_complete',False),('user_inventory_complete',False),('mounts',[1]),('references',[1]),('ports_free',False),('allocation_complete',False),('allocation_bytes',6*1024**3+1),('owner_digest_after','x'),('root_identity_after',[2,3])]:
   x=copy.deepcopy(o);x[key]=value
   with self.assertRaises(Refused):validate_retirement(b,a,x,n)
 def test_final_acceptance_requires_matching_outer_receipt(self):
  b,a,o,n=self.fixture();receipt=validate_retirement(b,a,o,n)
  inner={'nonce':n,'runtime_identity':b,'verdict':'PENDING_OUTER_RETIREMENT','workload_verdict':'PASS','errors':[],
         'retirement':{'pending_outer':True,'descendants_stopped':True}}
  self.assertEqual(finalize(inner,receipt)['verdict'],'PASS')
  inner['errors']=['retained failure'];self.assertEqual(finalize(inner,receipt)['verdict'],'FAIL')
  inner['nonce']='f'*32
  with self.assertRaises(Refused):finalize(inner,receipt)
if __name__=='__main__':unittest.main()
