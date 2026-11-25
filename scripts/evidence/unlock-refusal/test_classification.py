#!/usr/bin/env python3
"""Local synthetic classifier regressions; no services, mounts or network."""
import copy
import fcntl
import unittest
from unittest.mock import patch
import diagnostic as worker


def fixture():
 rows=[{'ino':42,'events':[
  {'phase':'acquire','at_ns':100,'done_ns':200,'rc':0},
  {'phase':'explicit-unlock','at_ns':300,'done_ns':400,'errno':11},
  {'phase':'close','at_ns':450,'rc':0}]}]
 records=[]
 for ident,phase,begin,rc,flags in [(1,1,150,0,fcntl.LOCK_EX|fcntl.LOCK_NB),(2,2,350,-13,fcntl.LOCK_UN),(3,3,460,0,0)]:
  common=dict(schema=1,id=ident,phase=phase,ino=42,owner=500,begin_ns=begin)
  records.extend([dict(common,kind='begin'),dict(common,kind='end',end_ns=begin+10,rc=rc,flags=flags,overflow=0,dropped_before=0,sent_mask=0,flock_sent_mask=0,events=[[2,rc,16,1,17]])])
 return rows,records


class Classification(unittest.TestCase):
 def test_matching_busy_and_again(self):
  for rc in (-13,-18):
   rows,records=fixture();records[3]['rc']=rc
   result=worker.classify_unlock_failure(rows,records)
   self.assertTrue(result['natural_failure_reproduced'])
   self.assertEqual(result['matching_unlock_ids'],[2])

 def test_unrelated_phase_failures_do_not_qualify(self):
  for phase in ('open','acquire','attributes','close'):
   rows,records=fixture()
   rows[0]['events'][1]={'phase':'explicit-unlock','at_ns':300,'done_ns':400,'rc':0}
   records[3]['rc']=0
   if phase=='acquire':
    rows[0]['events'][0].pop('rc');rows[0]['events'][0]['errno']=11;records[1]['rc']=-18
   else:rows[0]['events'].append({'phase':phase,'at_ns':500,'errno':11})
   self.assertFalse(worker.classify_unlock_failure(rows,records)['natural_failure_reproduced'],phase)

 def test_missing_dropped_ambiguous_and_malformed_trace(self):
  mutations=[
   lambda w,r:r.pop(),
   lambda w,r:r.reverse(),
   lambda w,r:r[3].pop('end_ns'),
   lambda w,r:r[3].update(end_ns=401),
   lambda w,r:r[3].update(end_ns=349),
   lambda w,r:r[3].update(overflow=False),
   lambda w,r:r[3].update(schema=True),
   lambda w,r:r.append(None),
   lambda w,r:w[0].update(ino=True),
   lambda w,r:r.pop(2),
   lambda w,r:r.append(copy.deepcopy(r[3])),
   lambda w,r:r[3].update(overflow=1),
   lambda w,r:r[5].update(dropped_before=1),
   lambda w,r:r[3].update(owner=501),
   lambda w,r:r[3].update(begin_ns=351),
   lambda w,r:r[3].pop('events'),
   lambda w,r:r[3].update(events=[]),
   lambda w,r:r[3].pop('sent_mask'),
   lambda w,r:r[3].update(flock_sent_mask=-1),
   lambda w,r:r[3].update(events=[[2]]),
   lambda w,r:w[0]['events'][1].pop('done_ns'),
   lambda w,r:w[0]['events'][1].update(done_ns=299),
   lambda w,r:w.append(copy.deepcopy(w[0])),
   lambda w,r:r.extend([dict(r[2],id=4),dict(r[3],id=4)]),
   lambda w,r:r[3].update(schema=2),
  ]
  for mutation in mutations:
   rows,records=fixture();mutation(rows,records)
   result=worker.classify_unlock_failure(rows,records)
   self.assertFalse(result['natural_failure_reproduced'])
   self.assertEqual(result['classification'],'unqualified_trace')

 def test_signature_needs_success_errno_owner_interval_and_result(self):
  mutations=[
   lambda w,r:w[0]['events'][0].update(rc=-1),
   lambda w,r:r[1].update(rc=-13),
   lambda w,r:w[0]['events'][1].update(errno=5),
   lambda w,r:r[3].update(rc=0),
   lambda w,r:r[3].update(flags=fcntl.LOCK_EX),
   lambda w,r:[x.update(owner=600) for x in r[2:4]],
   lambda w,r:[x.update(begin_ns=401) for x in r[2:4]],
   lambda w,r:w[0]['events'][0].update(done_ns=350),
  ]
  for mutation in mutations:
   rows,records=fixture();mutation(rows,records)
   self.assertFalse(worker.classify_unlock_failure(rows,records)['natural_failure_reproduced'])

 def test_invalid_containers_fail_closed(self):
  for rows,records in [(None,[]),([],None),([None],[]),([], [None])]:
   self.assertFalse(worker.classify_unlock_failure(rows,records)['natural_failure_reproduced'])

 def test_real_workload_records_intervals_and_preserves_failure(self):
  import pathlib,tempfile,json
  # Real file operations locally; only flock is a controlled seam. Every
  # explicit unlock fails once; later closes must not erase the error.
  def flock(fd,op):
   if op==fcntl.LOCK_UN:raise BlockingIOError(11,'controlled Linux unlock refusal')
  with tempfile.TemporaryDirectory() as tmp,patch.object(worker.fcntl,'flock',side_effect=flock):
   root=pathlib.Path(tmp);mount=root/'mount';mount.mkdir();out=root/'out';out.mkdir()
   self.assertEqual(worker.workload(mount,out),1)
   rows=json.loads((out/'workload.json').read_text())
   self.assertEqual(len(rows),128)
   for row in rows:
    acquire,unlock,close=row['events']
    self.assertEqual(acquire['rc'],0);self.assertEqual(unlock['errno'],11)
    self.assertEqual(close['rc'],0)
    self.assertLessEqual(acquire['at_ns'],acquire['done_ns'])
    self.assertLessEqual(acquire['done_ns'],unlock['at_ns'])
    self.assertLessEqual(unlock['at_ns'],unlock['done_ns'])
   self.assertFalse(worker.classify_unlock_failure(rows,[])['natural_failure_reproduced'])

if __name__=='__main__':unittest.main()
