import copy,unittest
from campaign_contract import build_plan,digest
from peer_view_inputs import dependencies,CONTRACT
from readiness import Refused

class PeerTests(unittest.TestCase):
 def fixture(self):
  plan=build_plan('/private/job',[20001,20002,20003],{k:'/usr/bin/'+k for k in ('make','cc','python','fusermount','supervisor','systemctl','systemd_run')})
  inputs=dict(build_digest='b'*64,source_digest='c'*64);events=[];owners={};nodes=[];views=[];stores={};observations={}
  def producer(i,role):
   pid=100+i;owners[pid]=99;exe=(plan['nodes'] if i<=3 else plan['clients'])[role][0]
   key=(253,3,10000+i,7);events.append(dict(kind='EXEC',pid=pid,path=exe,exe_key=key))
   process=dict(pid=pid,start_ticks=200+i,pid_namespace='pid:[1]',boot_id='1'*36)
   observations[role]=dict(process=process,executable=dict(resolved=exe,device=[253,3],metadata=[0,10000+i],generation=7,sha256='9'*64),build=dict(source_digest='c'*64,build_digest='b'*64,binaries={exe.rsplit('/',1)[1]:'9'*64}),cgroup='/user/efs-diag-'+('a'*32)+'.service/'+role)
   return dict(nonce='a'*32,build_digest='b'*64,source_digest='c'*64,pid=pid,producer_instance=f'{i:032x}',process_start_digest=digest(process))
  for i in range(1,4):
   role='node'+str(i);store=dict(path=plan['root']+'/stores/'+role,device=10,inode=1000+i,fresh=True);stores[role]=store
   nodes.append(dict(role=role,endpoint='127.0.0.1:'+str(plan['ports'][i-1]),store=store,producer=producer(i,role),export_salt=123,raft_status=f'node {i} root=1 salt=123 groups=2\ngroup 0 hosted=1 voters=0x7 joint=0\ngroup 2 hosted=1 voters=0x7 joint=0'))
  for i in range(1,3):views.append(dict(path=plan['mounts'][i-1],device='0:'+str(99+i),mount_id=9+i,mount_namespace=500,producer=producer(i+3,'client'+str(i))))
  made=dict(kind='FILE',pid=104,tid=104,op='OPEN',key=(0,100,42,1),magic=0x65735546,mntns=500,mount_id=10,mode=1<<20,timestamp=100)
  use=dict(kind='FILE',pid=104,tid=104,op='OPEN',key=(0,101,42,1),magic=0x65735546,mntns=500,mount_id=11,mode=0,timestamp=200)
  proof=dict(producer_observations=observations,plan=plan,inputs=inputs,nonce='a'*32,cluster=dict(nonce='a'*32,build_digest='b'*64,source_digest='c'*64,nodes=nodes),views=views,fresh_stores=stores,prelaunch_devices=['253:3'],owner_anchor=99,source_contract=CONTRACT.copy())
  return proof,events+[made,use],owners
 def test_bound_private_views_preserve_creation_dependency(self):
  proof,events,owners=self.fixture();rows=dependencies(proof,list(reversed(events)),owners,500,{(0,101,42,1)})
  self.assertEqual(len(rows),1);self.assertEqual(rows[0]['export_salt'],123);self.assertEqual(rows[0]['created_event']['timestamp'],100)
 def test_missing_reused_generation_namespace_mount_or_late_creation_refuses(self):
  for change in ('missing','duplicate','generation','namespace','mount','timestamp','producer'):
   proof,events,owners=self.fixture()
   if change=='missing':events.pop(-2)
   elif change=='duplicate':events.append(copy.deepcopy(events[-2]))
   elif change=='generation':events[-1]['key']=(0,101,42,2)
   elif change=='namespace':events[-1]['mntns']=501
   elif change=='mount':events[-1]['mount_id']=12
   elif change=='timestamp':events[-1]['timestamp']=99
   elif change=='producer':events[-1]['pid']=999
   with self.subTest(change=change),self.assertRaises(Refused):dependencies(proof,events,owners,500,{tuple(events[-1]['key'])})
 def test_unrelated_cluster_store_build_and_preexisting_view_refuse(self):
  for change in ('salt','store','build','lineage','contract','old_device','endpoint','start_digest','wrong_executable'):
   proof,events,owners=self.fixture()
   if change=='salt':proof['cluster']['nodes'][1]['export_salt']=124
   elif change=='store':proof['fresh_stores']['node1']['fresh']=False
   elif change=='build':proof['views'][1]['producer']['build_digest']='e'*64
   elif change=='lineage':owners[105]=98
   elif change=='contract':proof['source_contract']={}
   elif change=='old_device':proof['prelaunch_devices'].append('0:101')
   elif change=='start_digest':proof['views'][1]['producer']['process_start_digest']='f'*64
   elif change=='wrong_executable':
    for e in events:
     if e['kind']=='EXEC':e['exe_key']=(99,99,999,999)
   elif change=='endpoint':proof['plan']['clients']['client2'][1]='remote:1'
   with self.subTest(change=change),self.assertRaises(Refused):dependencies(proof,events,owners,500,{(0,101,42,1)})
 def test_pinned_descriptor_exec_still_requires_exact_inode(self):
  proof,events,owners=self.fixture()
  for e in events:
   if e['kind']=='EXEC':e['path']='/dev/fd/16'
  self.assertEqual(len(dependencies(proof,events,owners,500,{(0,101,42,1)})),1)
  events[0]['exe_key']=(99,99,999,999)
  with self.assertRaises(Refused):dependencies(proof,events,owners,500,{(0,101,42,1)})
 def test_unrelated_device_is_not_attributed(self):
  proof,events,owners=self.fixture();events[-1]['key']=(0,102,42,1)
  self.assertEqual(dependencies(proof,events,owners,500,{(0,102,42,1)}),[])
if __name__=='__main__':unittest.main()
