#!/usr/bin/env python3
"""One-shot F4 baseline/regression/full run; requires owned gate and fresh paths.

Build src/ from the recorded test commit first. baseline.py must be the exact
fragment_integrity.py exported from the recorded base commit. Raw output is
external to Git. No retry, assertion/timeout/durability override or foreign signal.
"""
import argparse,hashlib,json,os,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--root',type=Path,required=True)
p.add_argument('--source',required=True)
p.add_argument('--case',choices=('baseline','regression','full'),required=True)
a=p.parse_args();r=a.root.resolve();src=r/'src';raw=r/'raw';raw.mkdir(exist_ok=True)
assert r==Path('/tmp/efs-f4-oracle-20261113') and os.uname().nodename.split('.')[0]=='intel2'
assert 'task=F4-oracle-fix ' in Path('/tmp/efs-intel2-four-task-gate.lock/owner').read_text()
assert not (raw/(a.case+'-result.json')).exists() and not (raw/(a.case+'.log')).exists()
tmp=r/'tmp'/a.case;tmp.mkdir()
def processes():
 out=[]
 for p in Path('/proc').glob('[0-9]*'):
  try:out.append(dict(pid=int(p.name),exe=os.readlink(p/'exe'),args=(p/'cmdline').read_bytes().decode(errors='replace')))
  except OSError:pass
 return out
pre=dict(host=os.uname().nodename,utc=time.time(),processes=processes(),mounts=Path('/proc/mounts').read_text(),memory=Path('/proc/meminfo').read_text(),load=Path('/proc/loadavg').read_text(),disk=subprocess.check_output(['df','-h',str(r),'/data1'],text=True))
(raw/(a.case+'-preflight.json')).write_text(json.dumps(pre,indent=2))
assert int(next(l.split()[1] for l in pre['memory'].splitlines() if l.startswith('MemAvailable:'))) >= 6*1024*1024
assert __import__('shutil').disk_usage(r).free>=30*1024**3 and os.getloadavg()[0]<16
foreign=[x for x in pre['processes'] if Path(x['exe']).name in ('efsd','efs-fuse') and not x['exe'].startswith(str(r)+'/')]
env={k:v for k,v in os.environ.items() if not k.startswith(('EFS_','K22_'))}
env.update(TMPDIR=str(tmp),EFS_TRANSPORT='tcp',EFS_INTEGRITY_EVIDENCE_DIR=str(raw/(a.case+'-fixtures')))
if a.case=='baseline':
 cmd=['python3',str(r/'baseline-retain.py')]
elif a.case=='regression':cmd=['./tests/test_put_ticket']
else:cmd=['python3','tests/live/fragment_integrity.py']
limit=3600 if a.case=='full' else 120
with (raw/(a.case+'.log')).open('w') as log:
 log.write(json.dumps(dict(source=a.source,host=os.uname().nodename,case=a.case,command=cmd,cwd=str(src),environment={k:v for k,v in env.items() if k.startswith(('EFS_','TMPDIR'))},deadline_s=limit,foreign=foreign))+'\n');log.flush()
 start=time.monotonic();child=subprocess.Popen(cmd,cwd=src,env=env,stdout=log,stderr=subprocess.STDOUT)
 try:rc=child.wait(timeout=limit)
 except subprocess.TimeoutExpired:
  (raw/(a.case+'-deadline.json')).write_text(json.dumps(dict(pid=child.pid,deadline_s=limit)))
  raise  # Stop; inspect/clean only verified owned processes before doing anything else.
left=[x for x in processes() if x['exe'].startswith(str(src)+'/')]
mounts=[l for l in Path('/proc/mounts').read_text().splitlines() if str(r)+'/' in l]
log=raw/(a.case+'.log');result=dict(case=a.case,source=a.source,command=cmd,host=os.uname().nodename,exit=rc,seconds=time.monotonic()-start,verdict='PASS' if rc==0 and not left and not mounts else 'FAIL',leftovers=left,mounts=mounts,log_sha256=hashlib.sha256(log.read_bytes()).hexdigest())
(raw/(a.case+'-result.json')).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
assert not left and not mounts
