#!/usr/bin/env python3
"""Two-mount append prefix/EOF/truncate/concurrency oracle using the owned Cell.
Run only within linux_controller containment. Short-copy injection is NOT covered.
"""
import argparse, concurrent.futures, hashlib, importlib.util, json, os, signal, subprocess, sys
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--tree',required=True);p.add_argument('--root',required=True);p.add_argument('--out',required=True);p.add_argument('--worker',choices=['write','verify']);a=p.parse_args()
R=Path(a.root);O=Path(a.out);T=Path(a.tree)
def record(i,j):return hashlib.shake_256(('append-q26:%d:%d'%(i,j)).encode()).digest(4096)
prefix=hashlib.shake_256(b'prefix').digest(131069)
if a.worker:
 m=[R/'mnt0',R/'mnt1'];f=m[0]/'prefix'
 if a.worker=='write':
  with f.open('xb',buffering=0) as s:s.write(prefix);os.fsync(s.fileno())
  for i,n in enumerate([8,131080,3]):
   data=hashlib.shake_256(('tail%d'%i).encode()).digest(n)
   fd=os.open(f,os.O_WRONLY|os.O_APPEND)
   try:assert os.write(fd,data)==n;os.fsync(fd)
   finally:os.close(fd)
  trunc=m[0]/'truncate'
  with trunc.open('xb',buffering=0) as s:s.write(b'X'*4096);os.fsync(s.fileno())
  assert trunc.stat().st_size==4096
  os.truncate(m[1]/'truncate',100)
  fd=os.open(trunc,os.O_WRONLY|os.O_APPEND)
  try:assert os.write(fd,b'after-truncate')==14;os.fsync(fd)
  finally:os.close(fd)
  (m[0]/'shared').touch()
  def writer(i):
   fd=os.open(m[i%2]/'shared',os.O_WRONLY|os.O_APPEND)
   try:
    for j in range(32):assert os.write(fd,record(i,j))==4096
    os.fsync(fd)
   finally:os.close(fd)
  with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(writer,range(8)))
 expected=prefix+b''.join(hashlib.shake_256(('tail%d'%i).encode()).digest(n) for i,n in enumerate([8,131080,3]))
 for mount in m:
  assert (mount/'prefix').read_bytes()==expected
  assert (mount/'truncate').read_bytes()==b'X'*100+b'after-truncate'
  data=(mount/'shared').read_bytes();assert len(data)==8*32*4096
  assert sorted(data[k:k+4096] for k in range(0,len(data),4096))==sorted(record(i,j) for i in range(8) for j in range(32))
 print(json.dumps({'phase':a.worker,'status':'PASS','prefix_bytes':len(expected),'truncate_eof':114,'concurrent_records':256}));sys.exit(0)
O.mkdir();spec=importlib.util.spec_from_file_location('ior',T/'scripts/evidence/ior/ior_scaling.py');h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
args=argparse.Namespace(tree=str(T),port_base=19890,work=str(R),mounts=2,rdma_dev=None,efsd_arg=None,quota='4G',start_deadline=180,set_env=[])
c=h.Cell(args,3,O);c.env={k:v for k,v in c.env.items() if not k.startswith('EFS_')};c.env.update(EFS_TRANSPORT='tcp',EFS_DCACHE_HARD_BYTES='268435456',EFS_BUF_BUDGET_TRACE='1')
result={'source_binaries':{f:hashlib.sha256((T/f).read_bytes()).hexdigest() for f in ['efsd','efs-fuse','efs-mgmt']},'errors':[],'short_copy':'NOTRUN','admission_refusal':'NOTRUN'}
def interrupt(s,f):raise InterruptedError(str(s))
for sig in [signal.SIGTERM,signal.SIGHUP,signal.SIGINT]:signal.signal(sig,interrupt)
try:
 c.start();c.mount()
 for phase in ['write','verify']:
  if phase=='verify':
   assert c.unmount()==0 and not c.cleanup_errors
   c.mount()
  with (O/(phase+'.log')).open('x') as log:
   q=subprocess.run([sys.executable,__file__,'--tree',str(T),'--root',str(c.work),'--out',str(O),'--worker',phase],stdout=log,stderr=subprocess.STDOUT,timeout=180,env=c.env)
  assert q.returncode==0,(phase,q.returncode)
  result[phase]='PASS'
except BaseException as e:result['errors'].append(repr(e))
finally:
 for name,action in [('unmount',c.unmount),('stop',c.stop)]:
  try:result[name]=action()
  except BaseException as e:result['errors'].append(name+':'+repr(e))
 result['cleanup_errors']=c.cleanup_errors;result['mounts']=[str(m) for m in c.mnts if os.path.ismount(m)];result['groups']=[x.pid for x in c.procs if h.group_present(x)]
 result['status']='PASS' if result.get('verify')=='PASS' and not any(result[k] for k in ['errors','cleanup_errors','mounts','groups','unmount']) else 'FAIL'
 (O/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result));sys.exit(result['status']!='PASS')
