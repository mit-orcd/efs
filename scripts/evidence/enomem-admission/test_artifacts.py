import json,os,tempfile,unittest
from pathlib import Path
from containment import PinnedRoot
from artifacts import BuildArtifacts,CaptureFile
from readiness import Refused
HERE=Path(__file__).resolve().parent;REPO=HERE.parents[2]
class ArtifactTests(unittest.TestCase):
 def source(self,root):
  paths=['src/client/efs_fuse/'+n for n in ('write.c','append.c','main.c')]+['scripts/evidence/enomem-admission/'+n for n in ('terminal.h','capture.h')]
  for name in paths:
   p=root/'source'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((REPO/name).read_bytes());p.chmod(0o600)
  with PinnedRoot(root/'source') as pinned:sha=pinned.inventory()['digest']
  return BuildArtifacts(root,sha,'b'*64,paths)
 def test_current_source_diagnostic_stage_and_binary_pin(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();a=self.source(root);row=a.stage()
   self.assertEqual(set(row['generated']),{'write.c','append.c','main.c','terminal.h','capture.h'})
   self.assertIn('#define ENOMEM_BUILD_ID "'+'b'*64+'"',(root/'build/src/client/efs_fuse/capture.h').read_text())
   for name in ('efsd','efs-fuse','efs-mgmt'):(root/'build'/name).write_bytes(b'local fixture '+name.encode())
   proof=a.verify_build();self.assertEqual(len(proof['binaries']),3)
   (root/'build/efs-fuse').write_bytes(b'replaced')
   with self.assertRaises(Refused):a.executable_digest(root/'build/efs-fuse')
 def test_source_mode_or_content_change_refused(self):
  for mode in ('mode','content'):
   with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve();a=self.source(root);p=root/'source/src/client/efs_fuse/write.c'
    if mode=='mode':p.chmod(0o700)
    else:p.write_text('changed')
    with self.assertRaises(Refused):a.stage()
 def test_capture_frozen_inode_and_exit(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();c=CaptureFile(root,'client1.jsonl')
   identity=dict(nonce='a'*32,producer_instance='b'*32,build_digest='c'*64,source_digest='d'*64,process_start_digest='e'*64,pid=42)
   producer=dict(type='producer',schema=1,**identity)
   summary=dict(type='summary',schema=1,joined=1,requests=0,finished=0,total=0,retained=0,dropped=0,other_errors=0)
   os.write(c.write_fd,('\n'.join(json.dumps(r) for r in (producer,summary))+'\n').encode())
   try:
    self.assertTrue(c.collect(identity,0)['complete'])
    with self.assertRaises(Refused):c.collect(identity,1)
    (root/'client1.jsonl').rename(root/'kept.jsonl');(root/'client1.jsonl').write_text('replacement')
    with self.assertRaises(Refused):c.collect(identity,0)
   finally:c.close()
 def test_missing_helpers_and_existing_build_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();a=self.source(root);a.required.add('unrecorded-import.py')
   with self.assertRaises(Refused):a.stage()
 def test_lease_revocation_stops_source_copy(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();a=self.source(root)
   def revoked():raise Refused('lease revoked')
   with self.assertRaises(Refused):a.stage(revoked)
   self.assertEqual(list((root/'build').iterdir()),[])
if __name__=='__main__':unittest.main()
