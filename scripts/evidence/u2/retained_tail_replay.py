#!/usr/bin/env python3
"""Replay retained committed logs over an earlier valid stopped-fixture KV checkpoint.
All prior and final KV images remain; no log bytes or running process are modified.
Usage: TMPDIR=<dir> EFS_SRC_ID=<commit> retained_tail_replay.py <built tree>
(needs FUSE, libefs.a and efsd built in the tree).
"""
import hashlib,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1]).resolve();sys.path[:0]=[str(root/'tests'),str(root/'tests/live')]
import k33_daemons as k
from raft_tail import commands,applied_index
if not k.fuse_ok():print('U2 retained-tail replay NOTRUN: FUSE unavailable');raise SystemExit(3)
work=Path(tempfile.mkdtemp(prefix='u2-tail-',dir=os.environ['TMPDIR']));print('owned fixture',work,flush=True)
env=dict(os.environ,EFS_TRANSPORT='tcp',EFS_FAULT_DIR_SPREAD_MIN='4');c=k.Cluster(work,'c',(1,2,3),env)
reader=work/'cursor-reader';source=root/'tests/live/applied_checkpoint_read.c'
compile=['cc','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(source),str(root/'libefs.a'),'-pthread','-lm','-ldl','-libverbs','-o',str(reader)]
p=subprocess.run(compile,text=True,capture_output=True);(work/'compile.json').write_text(json.dumps(dict(command=compile,exit=p.returncode,stdout=p.stdout,stderr=p.stderr),indent=2));assert p.returncode==0
(work/'reader-source.c').write_bytes(source.read_bytes())
def cursor(path):
 p=subprocess.run([str(reader),str(path),'--cursor'],text=True,capture_output=True);assert p.returncode==0,p.stderr
 return {int(g):int(i) for g,i in (line.split() for line in p.stdout.splitlines())}
def stop():
 for n in (3,2,1):c.stop(n)
 assert not c.procs
 def live_pid():return [line for line in subprocess.check_output(['ps','-eo','pid,args'],text=True).splitlines() if str(c.dir) in line]
 assert not live_pid(),'fixture process remains after exact stop'
def start():
 for n in (1,2,3):c.restart(n,quota='8G')
 c.wait_voters((1,2,3),lambda n,v:v=={0:(1,7),2:(1,7)})
try:
 for n in (1,2,3):c.start(n,join=None if n==1 else 1,quota='8G')
 c.wait_voters((1,2,3),lambda n,v:v=={0:(1,7),2:(1,7)})
 m=k.Mount(c,1,'baseline');(m.path/'warm').write_bytes(b'U2 checkpoint warm')
 directory=m.path/'retired';directory.mkdir()
 for i in range(16):(directory/('seed%d'%i)).write_bytes(b'x')
 for child in directory.iterdir():child.unlink()
 m.close();k.assert_replicas_identical(c);stop()
 baseline=work/'baseline';baseline.mkdir();base={};markers={}
 for n in (1,2,3):
  md=c.dir/('n%d'%n)/'mdraft';saved=baseline/('n%d'%n);saved.mkdir()
  shutil.copytree(md/'kv',saved/'kv');base[n]=cursor(saved/'kv');markers[n]={}
  for g in (0,2):
   name='applied.%d'%g;shutil.copy2(md/name,saved/name);markers[n][g]=applied_index(saved/name)
 start();m=k.Mount(c,1,'mutate');(m.path/'retired').rmdir()
 target=m.path/'tail-file';body=b''.join((('tail-%02d'%i).encode()*4096) for i in range(8))
 fd=os.open(target,os.O_CREAT|os.O_WRONLY|os.O_APPEND,0o600)
 try:
  for begin in range(0,len(body),16384):chunk=body[begin:begin+16384];assert os.write(fd,chunk)==len(chunk)
  os.fsync(fd)
 finally:os.close(fd)
 expected=body[:65649];os.truncate(target,len(expected));assert target.read_bytes()==expected
 m.close();k.assert_replicas_identical(c);stop()
 after=work/'after-mutations';after.mkdir();final={};retained={};restored={}
 for n in (1,2,3):
  md=c.dir/('n%d'%n)/'mdraft';saved=after/('n%d'%n);saved.mkdir()
  final[n]=cursor(md/'kv');assert any(final[n][g]>base[n][g] for g in (0,2))
  entries=commands(md/'log/raft.log',final[n]);retained[n]={}
  for g in (0,2):
   first=max(base[n][g],markers[n][g])+1;last=final[n][g]
   missing=[i for i in range(first,last+1) if (g,i) not in entries];assert not missing,('committed tail unavailable',n,g,missing)
   selected=[(i,entries[g,i][1]) for i in range(first,last+1)]
   retained[n][g]=dict(first=first,last=last,count=len(selected),commands=[dict(index=i,tag=cmd[0] if cmd else None,sha256=hashlib.sha256(cmd).hexdigest()) for i,cmd in selected])
  # Preserve final KV and checkpoint files, then restore copied prefix files.
  (md/'kv').rename(saved/'kv')
  shutil.copytree(baseline/('n%d'%n)/'kv',md/'kv')
  for g in (0,2):
   name='applied.%d'%g;shutil.copy2(md/name,saved/name);shutil.copy2(baseline/('n%d'%n)/name,md/name)
  restored[n]=cursor(md/'kv');assert restored[n]==base[n]
 proof=dict(source=os.environ.get('EFS_SRC_ID','unset'),baseline_cursor=base,baseline_applied=markers,final_cursor=final,restored_cursor=restored,retained_commands=retained,expected_size=len(expected),expected_sha256=hashlib.sha256(expected).hexdigest(),reader_sha256=hashlib.sha256(reader.read_bytes()).hexdigest())
 (work/'replay-proof-before.json').write_text(json.dumps(proof,indent=2))
 start();k.assert_replicas_identical(c)
 positions={n:{g:k.kv_position(c,n,g) for g in (0,2)} for n in (1,2,3)}
 assert all(positions[n][g][0]>=final[n][g] for n in (1,2,3) for g in (0,2)),positions
 m=k.Mount(c,2,'replayed');assert (m.path/'warm').read_bytes()==b'U2 checkpoint warm'
 assert not (m.path/'retired').exists();target=m.path/'tail-file';assert target.read_bytes()==expected
 fd=os.open(target,os.O_WRONLY|os.O_APPEND)
 try:assert os.write(fd,b'replayed-tail')==13;os.fsync(fd)
 finally:os.close(fd)
 assert target.read_bytes()==expected+b'replayed-tail'
 m.close();k.assert_replicas_identical(c)
 proof.update(replayed_positions=positions,pass_=True)
 (work/'replay-proof-after.json').write_text(json.dumps(proof,indent=2))
 print('U2 retained-tail replay PASS: earlier KV prefix restored, CRC-validated committed tail reapplied, parent retirement and append/truncate bytes preserved, continuation and equal-index digests',flush=True)
finally:c.stop_all();print('retained owned fixture',work,flush=True)
