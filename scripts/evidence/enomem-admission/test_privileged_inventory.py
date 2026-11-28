import json,socket,unittest,signal,time
from unittest.mock import Mock,patch
from privileged_inventory import receive,request,Broker,capture_deadline
from readiness import Refused

class BrokerTests(unittest.TestCase):
 def test_protocol_bound_and_json(self):
  a,b=socket.socketpair()
  try:
   a.sendall(b'{"nonce":"test"}');a.shutdown(socket.SHUT_WR)
   self.assertEqual(receive(b,100),{'nonce':'test'})
  finally:a.close();b.close()
  a,b=socket.socketpair()
  try:
   a.sendall(b'x'*20);a.shutdown(socket.SHUT_WR)
   with self.assertRaisesRegex(Refused,'protocol bound'):receive(b,10)
  finally:a.close();b.close()
 def test_peer_must_be_inside_exact_nonce_unit(self):
  broker=Broker.__new__(Broker);broker.uid=1000;broker.nonce='a'*32
  with patch('privileged_inventory.Path.read_text',return_value='0::/other.service'):
   with self.assertRaisesRegex(Refused,'outside admitted cgroup'):
    with broker.frozen(123):self.fail('unowned cgroup admitted')
 def test_exception_thaws_fixture(self):
  broker=Broker.__new__(Broker);broker.uid=1000;broker.nonce='a'*32
  membership='0::/user.slice/user-1000.slice/user@1000.service/app.slice/efs-diag-'+broker.nonce+'.service/supervisor'
  group=Mock();group.fd=7;manager=Mock();manager.__enter__=Mock(return_value=group);manager.__exit__=Mock(return_value=False)
  with patch('privileged_inventory.Path.read_text',return_value=membership),patch('privileged_inventory.PinnedRoot',return_value=manager),patch('privileged_inventory.os.listdir',return_value=[]),patch('privileged_inventory.os.fstat',return_value=Mock(st_uid=1000)),patch('privileged_inventory.os.open',return_value=8),patch('privileged_inventory.os.close'),patch('privileged_inventory.os.lseek'),patch('privileged_inventory.os.write',return_value=1) as write,patch('privileged_inventory.os.read',side_effect=[b'populated 1\nfrozen 1\n',b'',b'frozen 1\n']):
   with self.assertRaisesRegex(Refused,'broker snapshot deadline'):
    with broker.frozen(123):
     with capture_deadline(time.monotonic()+.02):
      signal.pause()  # A blocked operation must be interrupted, then thawed.
   self.assertEqual(signal.getitimer(signal.ITIMER_REAL),(0.0,0.0))
   self.assertEqual([c.args for c in write.call_args_list],[(8,b'1'),(8,b'0')])

 def test_unchanged_membership_but_thawed_group_refuses(self):
  broker=Broker.__new__(Broker);broker.uid=1000;broker.nonce='a'*32
  membership='0::/user.slice/user-1000.slice/user@1000.service/app.slice/efs-diag-'+broker.nonce+'.service/supervisor'
  group=Mock();group.fd=7;manager=Mock();manager.__enter__=Mock(return_value=group);manager.__exit__=Mock(return_value=False)
  reads=[b'frozen 1\n',b'',b'frozen 1\n',b'',b'frozen 0\n']
  with patch('privileged_inventory.Path.read_text',return_value=membership),patch('privileged_inventory.PinnedRoot',return_value=manager),patch('privileged_inventory.os.listdir',return_value=[]),patch('privileged_inventory.os.fstat',return_value=Mock(st_uid=1000)),patch('privileged_inventory.os.open',return_value=8),patch('privileged_inventory.os.close'),patch('privileged_inventory.os.lseek'),patch('privileged_inventory.os.write',return_value=1) as write,patch('privileged_inventory.os.read',side_effect=reads):
   with self.assertRaisesRegex(Refused,'thawed during inventory'):
    with broker.frozen(123):pass
   self.assertEqual([c.args for c in write.call_args_list],[(8,b'1'),(8,b'0')])

class SnapshotTests(unittest.TestCase):
 def broker(self):
  broker=Broker.__new__(Broker);broker.root='/owner';broker.host={};broker.scan_retries=[];return broker
 def test_exit_between_inventory_and_cgroup_retries_whole_snapshot(self):
  broker=self.broker();identity={'pid':42,'start_ticks':5}
  rows=[{'complete':True,'processes':[identity]},{'complete':True,'processes':[]}]
  with patch('privileged_inventory.inventory',side_effect=rows) as scan,patch('privileged_inventory.Path.read_text',side_effect=FileNotFoundError('exited')):
   row,groups=broker.snapshot(lambda:0)
  self.assertEqual(scan.call_count,2);self.assertEqual(groups,{});self.assertEqual(row['processes'],[])
  self.assertEqual(broker.scan_retries[0][0]['phase'],'cgroup membership')
 def test_producer_helpers_do_not_replace_recorded_leader(self):
  broker=self.broker();broker.uid=1000;broker.nonce='a'*32
  group='/user.slice/user-1000.slice/user@1000.service/app.slice/efs-diag-'+broker.nonce+'.service/client1'
  leader={'pid':42,'start_ticks':5};helper={'pid':43,'start_ticks':6}
  broker.producer_observations={'client1':dict(process=leader,cgroup=group)}
  groups={'42':'0::'+group,'43':'0::'+group}
  broker.observe_producers({'processes':[helper,leader]},groups,lambda:0)
  for processes in ([helper],[helper,dict(pid=42,start_ticks=9)]):
   with self.assertRaisesRegex(Refused,'producer process replaced'):
    broker.observe_producers({'processes':processes},groups,lambda:0)
  with self.assertRaisesRegex(Refused,'producer process replaced'):
   broker.observe_producers({'processes':[leader]}, {'42':'0::/different'},lambda:0)
 def test_repeated_exit_or_replacement_refuses(self):
  for failure in (FileNotFoundError('exited'),None):
   broker=self.broker();row={'complete':True,'processes':[{'pid':42,'start_ticks':5}]}
   with patch('privileged_inventory.inventory',return_value=row) as scan,patch('privileged_inventory.Path.read_text',side_effect=failure,return_value='0::/unit'),patch('privileged_inventory.process_identity',return_value={'pid':42,'start_ticks':6}):
    with self.assertRaisesRegex(Refused,'three attempts'):broker.snapshot(lambda:0)
   self.assertEqual(scan.call_count,3);self.assertEqual(len(broker.scan_retries),3)

if __name__=='__main__':unittest.main()
