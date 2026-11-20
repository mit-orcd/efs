#!/usr/bin/env python3
"""Inventory or exact-owned cleanup after all U5 runners have exited.

Never kills a process or unmounts anything. Refuses cleanup if any owned runtime
process/mount remains. Retains text evidence and requested final bytes before
calling edelete on the one exact owned scratch tree, then removes its own gate.
"""
import hashlib,json,os,shutil,subprocess,sys,time,tarfile
from pathlib import Path
W=Path('/tmp/efs-U5-20261119-f49815c39');A=Path.home()/'efs-artifacts/U5-20261119'
G=Path('/tmp/efs-five-tasks-20261118-fcstor012.lock')
ID='f49815c392c6b4bc8a9a08a9a30de4b91e502e54'
assert sys.argv[1:] in (['--inventory'],['--delete'])
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def inventory():
 ancestors=set();pid=os.getpid()
 while pid>1 and pid not in ancestors:
  ancestors.add(pid)
  try:pid=int(Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[1])
  except (OSError,ValueError,IndexError):break
 raw=subprocess.check_output(['ps','-eo','user,pid,ppid,args'],text=True);owned=[]
 for l in raw.splitlines()[1:]:
  f=l.split(None,3)
  if len(f)!=4 or int(f[1]) in ancestors:continue
  try:cwd=os.readlink('/proc/'+f[1]+'/cwd')
  except OSError:cwd=''
  if str(W) in f[3] or cwd==str(W) or cwd.startswith(str(W)+'/'):owned.append(l)
 mounts=[l for l in Path('/proc/self/mountinfo').read_text().splitlines() if l.split()[4]==str(W) or l.split()[4].startswith(str(W)+'/')]
 return dict(time=time.time(),processes=owned,mounts=mounts,all_processes=raw,listeners=subprocess.check_output(['ss','-ltnp'],text=True))
record=inventory(); print(json.dumps({k:v for k,v in record.items() if k not in ('all_processes','listeners')},indent=2))
if sys.argv[1]=='--inventory':sys.exit(bool(record['processes'] or record['mounts']))
assert not record['processes'] and not record['mounts'],'runtime resource remains: refuse deletion'
assert not W.is_symlink() and not G.is_symlink() and W.is_dir() and G.is_dir()
owner=(G/'owner').read_text();assert all(x in owner.splitlines() for x in ['task=U5','path='+str(W),'source='+ID])
assert json.loads((A/'gates-exit.json').read_text())['finished']
contents=json.loads((A/'contents/results.json').read_text());assert len(contents)==3
for x in contents:
 p=A/'contents'/('run-'+str(x['run'])+'-final-content.bin');assert p.stat().st_size==x['bytes'] and sha(p)==x['sha256']
(A/'cleanup-before.json').write_text(json.dumps(record,indent=2)+'\n')
repro=A/'reproduction';repro.mkdir()
for p in W.glob('*.py'):shutil.copy2(p,repro/p.name)
# Preserve full sanitizer binary identity before pruning copied build trees.
identities={}
for mode in ('asan','tsan'):
 tree=W/'tmp'/mode/'build'
 for name in ('efsd','efs-fuse','efs-mgmt','tests/faults/efsd'):
  p=tree/name
  if p.is_file():identities[mode+'/'+name]=sha(p)
(A/'sanitizer-binary-hashes.json').write_text(json.dumps(identities,indent=2)+'\n')
for tree_name in ('src','faults'):
 for name in ('efsd','efs-fuse','efs-mgmt','tests/faults/efsd'):
  p=W/tree_name/name
  if p.is_file():identities[tree_name+'/'+name]=sha(p)
(A/'final-binary-hashes.json').write_text(json.dumps(identities,indent=2)+'\n')
mismatches=[];checked=0
with tarfile.open(W/'source.tar.gz') as archive:
 for member in archive:
  if not member.isfile():continue
  expected=hashlib.sha256(archive.extractfile(member).read()).hexdigest()
  for tree in ('src','faults'):
   actual=W/tree/member.name
   checked+=1
   if not actual.is_file() or sha(actual)!=expected:mismatches.append(tree+'/'+member.name)
(A/'final-source-audit.json').write_text(json.dumps(dict(source=ID,archive_sha256=sha(W/'source.tar.gz'),checked=checked,mismatches=mismatches),indent=2)+'\n')
assert not mismatches,mismatches

# Retain all small text logs/results from failed fixtures without traversing
# mounts or copying source/build trees, runtime stores or generated payloads.
for directory,dirs,files in os.walk(W,followlinks=False):
 dirs[:]=[d for d in dirs if d not in ('src','faults','libfuse','build','.git','n1','n2','n3','n4','store','data','raft','wal') and not os.path.ismount(Path(directory)/d)]
 for name in files:
  p=Path(directory)/name
  if p.is_symlink() or p.suffix not in ('.log','.json','.txt','.tsv','.out','.err','.stderr','.stdout','.c','.h') or p.stat().st_size>50*1024*1024:continue
  with p.open('rb') as f:prefix=f.read(4096)
  if b'\0' in prefix:continue
  dest=A/'final-text'/p.relative_to(W);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
cmd=[str(Path.home()/'bin/edelete'),'--force','--delete',str(W)]
with (A/'edelete.log').open('xb') as f:r=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
assert r.returncode==0 and not W.exists(),r.returncode
assert (G/'owner').read_text()==owner
(G/'owner').unlink();G.rmdir()
after=inventory();assert not after['processes'] and not after['mounts']
(A/'cleanup-after.json').write_text(json.dumps(dict(**after,command=cmd,returncode=r.returncode,scratch_absent=not W.exists(),gate_absent=not G.exists(),owner=owner),indent=2)+'\n')
(A/'PRUNED.txt').write_text('Exact owned scratch removed after evidence save and no-process/no-mount checks. Source/fault/sanitizer build trees, stores, compressed transfer archive and temporary generated payloads are reproducible from source and reproduction scripts. Text logs, binary/source identities, all failed outcomes and the explicitly requested three final-content snapshots are retained externally; snapshots kept for the open REPORT-latency finding. No foreign tree or resource was modified.\n')
print('PASS exact owned cleanup; external evidence and final bytes retained')
