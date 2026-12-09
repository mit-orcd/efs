#!/usr/bin/env python3
"""Private loopback control; normal product and original suite deadlines.
No active-soak paths. Every product and suite runs in an owned bounded user unit.
"""
import hashlib,json,os,signal,subprocess,sys,threading,time,shutil
from pathlib import Path
from store_inspection import inspect_store
R=Path('/tmp/efs-four-timeouts-20261122')
O=Path.home()/'efs-artifacts/four-timeouts-20261122'
revision=sys.argv[1]
assert len(revision)==9 and all(c in '0123456789abcdef' for c in revision)
S=R/('qualification-'+revision); label='mountguard-'+revision
W=R/label;W.mkdir();out=O/label;out.mkdir()
assert hashlib.sha256((S/'tests/posix/posix_suite.py').read_bytes()).hexdigest()=='08e7c4476648cf0a7cb4090147165042e3b373687b383e76e77547624f063424'
sys.path.insert(0,str(S/'tests'));import k33_daemons as k
k.EFSD=S/'efsd';k.FUSE=S/'efs-fuse';k.MGMT=S/'efs-mgmt'
units=[];mu=threading.Lock();halt=threading.Event();bad=[]
prefix='efs-four-timeouts-20261122-'+label

def run(*args,**kw):return subprocess.run(*args,**kw)
def stop_unit(u):
 return run(['systemctl','--user','stop',u],capture_output=True,text=True,timeout=55)
def inspect(u):
 p=run(['systemctl','--user','show',u,'-p','Id','-p','ActiveState','-p','MainPID','-p','ControlGroup','-p','MemoryMax','-p','RuntimeMaxUSec','-p','KillMode','-p','Result','-p','ExecMainStatus'],capture_output=True,text=True,timeout=5)
 return p.stdout

def start_owned(role,args,memory,seconds,log):
 u=prefix+'-'+role+'.service'
 if run(['systemctl','--user','show',u,'-p','LoadState','--value'],capture_output=True,text=True,timeout=5).stdout.strip()!='not-found':raise RuntimeError('unit exists '+u)
 cmd=['systemd-run','--user','--wait','--pipe','--quiet','--unit='+u,'-p','Type=exec','-p','MemoryMax='+memory,'-p','RuntimeMaxSec='+str(seconds),'-p','KillMode=control-group','-p','TimeoutStopSec=45s','-p','Restart=no','--setenv=EFS_TRANSPORT=tcp','--setenv=TMPDIR='+str(R/'tmp')]+[str(x) for x in args]
 with mu:units.append(u)
 p=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT)
 deadline=time.monotonic()+5
 while time.monotonic()<deadline:
  info=inspect(u)
  if 'ActiveState=active' in info: break
  if p.poll() is not None: raise RuntimeError('unit exited before validation '+u)
  time.sleep(.05)
 expected=int(memory[:-1])*1024**2
 if ('MemoryMax='+str(expected)) not in info or 'KillMode=control-group' not in info: raise RuntimeError('unit limits unverified '+u+' '+info)
 (out/(role+'-admission.txt')).write_text(info)
 return p,u

def guard():
 while not halt.wait(2):
  try:
   lease=json.loads((R/'lease.json').read_text())
   if lease.get('allow_write') is not True or lease.get('valid_until',0)<=time.time():raise RuntimeError('lease expired/denied')
   if shutil.disk_usage(R).free<=5*1024**3 or shutil.disk_usage('/').free<=1024**3:raise RuntimeError('disk floor')
   m=dict(x.split(':',1) for x in Path('/proc/meminfo').read_text().splitlines())
   if int(m['MemAvailable'].split()[0])<=204800:raise RuntimeError('memory floor')
   receipt=inspect_store(W)
   (out/'last-store-inspection.json').write_text(json.dumps(receipt))
   if not receipt['ok']:raise RuntimeError('store inspection '+json.dumps(receipt))
   if receipt['bytes']>=6*1024**3:raise RuntimeError('store threshold')
  except Exception as e:
   bad.append(str(e));(out/'guard-failure.json').write_text(json.dumps(bad))
   with mu:own=list(units)
   for u in reversed(own):
    try:stop_unit(u)
    except Exception as ex:bad.append(str(ex))
   return

class Cluster(k.Cluster):
 def start(self,i,join=None,**kw):
  k.store_root();store=self.dir/f'n{i}';store.mkdir()
  args=[k.EFSD]+([self.ep(i)] if join is None else ['--join',self.ep(join),'--listen',self.ep(i)])+[store,'--quota','2G','--writers','2','--discovery-port','0']
  with open(self.dir/f'n{i}.log','w') as log:self.procs[i],u=start_owned('node'+str(i),args,'512M',600,log)
  self.unit_map[i]=u
  return self.procs[i]
 def stop(self,i,sig=signal.SIGTERM):
  self.expected.add(i)
  p=self.procs.pop(i,None)
  if p:
   stop_unit(self.unit_map[i]);p.wait(timeout=10)

# This wrapper gives Mount its standard argv while bounding the actual client.
wrapper=R/'fuse-wrapper.py'
wrapper.write_text('#!/usr/bin/python3\nimport os,sys\nos.execvp("systemd-run",["systemd-run","--user","--wait","--pipe","--quiet","--unit='+prefix+'-client.service","-p","Type=exec","-p","MemoryMax=250M","-p","RuntimeMaxSec=600s","-p","KillMode=control-group","-p","TimeoutStopSec=45s","-p","Restart=no","--setenv=EFS_TRANSPORT=tcp","'+str(S/'efs-fuse')+'"]+sys.argv[1:])\n')
wrapper.chmod(0o700);k.FUSE=wrapper
unit_client=prefix+'-client.service'
assert run(['systemctl','--user','show',unit_client,'-p','LoadState','--value'],capture_output=True,text=True).stdout.strip()=='not-found'
c=Cluster(W,'cluster',(1,2,3),dict(os.environ,EFS_TRANSPORT='tcp'));c.unit_map={};m=None;peer=None;load=None;load2=None;extra_mounts=[];samples=[]
result={'source':revision,'label':label,'topology':'three loopback daemons, four mounts, eight background workers,20s warmup then original 300MiB truncate case','cases':[],'units':[],'guard_failures':bad,'acceptance':'isolated control only, not distributed-soak qualification'}
t=threading.Thread(target=guard,daemon=True);t.start()
try:
 for i in (1,2,3):c.start(i,join=None if i==1 else 1)
 c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
 with mu:units.append(unit_client)
 m=k.Mount(c,1,'mnt')
 info=inspect(unit_client)
 assert 'MemoryMax=262144000' in info and 'KillMode=control-group' in info,info
 (out/'client-admission.txt').write_text(info)
 (out/'manifest.json').write_text(json.dumps(dict(source=result['source'],ports=c.ports,units=units,store=str(W),mount=str(m.path),limits={'daemon':536870912,'client':262144000,'suite':262144000},suite_sha256=hashlib.sha256((S/'tests/posix/posix_suite.py').read_bytes()).hexdigest()),indent=2))
 # Stop only our positively identified private FUSE client, then compare
 # guard behavior without changing its four-second production deadline.
 props=dict(x.split('=',1) for x in inspect(unit_client).splitlines() if '=' in x)
 pid=int(props['MainPID']); cmdline=Path('/proc/'+str(pid)+'/cmdline').read_bytes().split(b'\0')
 assert cmdline[0].decode()==str(S/'efs-fuse'),cmdline
 assert str(m.path).encode() in cmdline,cmdline
 os.kill(pid,signal.SIGSTOP)
 try:
  time.sleep(2)
  proof={'client_pid':pid,'mount':str(m.path),'old_guard':'NOTRUN'}
  try:
   old=run(['du','-sx','-B1',str(W)],capture_output=True,text=True,timeout=4)
   proof['old_guard']={'exit':old.returncode,'stdout':old.stdout,'stderr':old.stderr}
  except subprocess.TimeoutExpired:proof['old_guard']='TIMEOUT at unchanged4s'
  proof['new_guard']=inspect_store(W)
  (out/'mount-inspection-proof.json').write_text(json.dumps(proof,indent=2))
  assert proof['new_guard']['ok'],proof
 finally:os.kill(pid,signal.SIGCONT)
 (W/'lease.json').symlink_to(R/'lease.json')
 peerwrap=R/'fuse-peer-wrapper.py'
 peerwrap.write_text(wrapper.read_text().replace(prefix+'-client.service',prefix+'-peer.service'));peerwrap.chmod(0o700);k.FUSE=peerwrap
 with mu:units.append(prefix+'-peer.service')
 peer=k.Mount(c,2,'peer')
 info=inspect(prefix+'-peer.service');assert 'MemoryMax=262144000' in info and 'KillMode=control-group' in info,info
 (out/'peer-admission.txt').write_text(info)
 with open(out/'load.log','w') as log:
  load,loadunit=start_owned('load',[sys.executable,S/'scripts/soak/workload.py','run',m.path,peer.path,'four-timeouts-load',W/'load',str(time.time()),'450'],'250M',515,log)
 for role,node in [('client-c',2),('client-d',1)]:
  pw=R/(role+'-wrapper.py');pw.write_text(wrapper.read_text().replace(prefix+'-client.service',prefix+'-'+role+'.service'));pw.chmod(0o700);k.FUSE=pw
  with mu:units.append(prefix+'-'+role+'.service')
  extra_mounts.append(k.Mount(c,node,role))
  info=inspect(prefix+'-'+role+'.service');assert 'MemoryMax=262144000' in info and 'KillMode=control-group' in info,info
  (out/(role+'-admission.txt')).write_text(info)
 with open(out/'load2.log','w') as log:
  load2,loadunit2=start_owned('load2',[sys.executable,S/'scripts/soak/workload.py','run',extra_mounts[0].path,extra_mounts[1].path,'four-timeouts-load2',W/'load2',str(time.time()),'450'],'250M',515,log)
 def sample():
  rows={}
  with mu:targets=list(units)
  for unit in targets:
   if not any(unit.endswith('-'+x+'.service') for x in ('client','peer','client-c','client-d')):continue
   info=inspect(unit);props=dict(x.split('=',1) for x in info.splitlines() if '=' in x)
   cg=props.get('ControlGroup','');row={'pid':props.get('MainPID'),'cgroup':cg}
   if cg:
    for name in ('memory.current','memory.swap.current','memory.events','memory.stat','memory.pressure'):
     try:row[name]=(Path('/sys/fs/cgroup')/cg.lstrip('/')/name).read_text()
     except OSError as e:row[name]='unavailable:'+str(e)
   rows[unit]=row
  samples.append({'time':time.time(),'clients':rows})
  (out/'memory-samples.json').write_text(json.dumps(samples[-64:],indent=2))
 for n in range(2):
  if bad:raise RuntimeError('guard refused during warmup')
  sample();time.sleep(10)
 sample()
 with open(out/'history-prime.log','w') as log:
  prime,primeunit=start_owned('history-prime',[sys.executable,S/'tests/posix/posix_suite.py',m.path,'--suite','all','--filter','truncate_big_ftruncate_honest','--jobs','1','--results',out/'history-prime.tsv'],'250M',205,log)
  while prime.poll() is None:
   sample()
   try:prime.wait(timeout=10)
   except subprocess.TimeoutExpired:pass
 result['prime']={'exit':prime.returncode,'tsv':(out/'history-prime.tsv').read_text() if (out/'history-prime.tsv').exists() else None}
 if prime.returncode!=0:raise RuntimeError('original history prerequisite failed; preserve before comparison')
 sample()
 for case,budget in [('concurrent_creates_same_dir',15),('dir_many_files',75),('mtime_monotonic_many_writes',15),('names_crazy_dirs',15)]:
  if bad:raise RuntimeError('guard refused')
  sample();tsv=out/(case+'.tsv');begin=time.monotonic()
  with open(out/(case+'.log'),'w') as log:
   p,u=start_owned(case.replace('_','-'),[sys.executable,S/'tests/posix/posix_suite.py',m.path,'--filter',case,'--jobs','1','--results',tsv],'250M',budget+25,log)
   rc=p.wait(timeout=budget+80)
  row=dict(case=case,deadline=budget,exit=rc,seconds=time.monotonic()-begin,result=tsv.read_text() if tsv.exists() else None,unit=inspect(u))
  result['cases'].append(row);(out/'progress.json').write_text(json.dumps(result,indent=2))
except BaseException as e:
 result['exception']=repr(e)
finally:
 if load2:
  (W/'drain.request').touch()
  try:load2.wait(timeout=55)
  except Exception as e:result['load2_drain_error']=repr(e)
  if (W/'load2/status.json').exists():result['background_load2']=json.loads((W/'load2/status.json').read_text())
 for mount in extra_mounts:
  try:mount.close()
  except Exception as e:result.setdefault('extra_mount_cleanup_errors',[]).append(repr(e))
 if load:
  (W/'drain.request').touch()
  try:load.wait(timeout=55)
  except Exception as e:result['load_drain_error']=repr(e)
  if (W/'load/status.json').exists():result['background_load']=json.loads((W/'load/status.json').read_text())
 if peer:
  try:peer.close()
  except Exception as e:result['peer_cleanup_error']=repr(e)
 if m:
  try:m.close();result['client_exit']=m.p.returncode;result['mount_remaining']=m.mounted()
  except Exception as e:result['mount_cleanup_error']=repr(e)
 try:c.stop_all()
 except Exception as e:result['cluster_cleanup_error']=repr(e)
 with mu:own=list(units)
 for u in reversed(own):
  try:stop_unit(u);result['units'].append(inspect(u))
  except Exception as e:result['units'].append(u+': '+repr(e))
 halt.set();t.join(timeout=10)
 result['guard_failures']=list(bad)
 result['owned_mounts']=[x for x in Path('/proc/mounts').read_text().splitlines() if str(W) in x]
 (out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result),flush=True)
