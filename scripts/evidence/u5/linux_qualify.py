#!/usr/bin/env python3
"""U5 exact-source Linux qualification. Run only after reservation/inventory.

Private paths are fixed deliberately. No foreign cleanup, retries or changed
workload bounds. Monitoring samples are observation, never workload settling.
"""
import hashlib,json,os,re,signal,subprocess,sys,threading,time
from pathlib import Path
W=Path('/tmp/efs-U5-20261119-f49815c39')
A=Path.home()/'efs-artifacts/U5-20261119'
G=Path('/tmp/efs-five-tasks-20261118-fcstor012.lock')
ID='f49815c392c6b4bc8a9a08a9a30de4b91e502e54'
ARCHIVE='d89d464a43825b1f4cd6fb76a4afc46c1ce29e46d89302809af6013bd6fd98b9'
assert len(sys.argv)==2 and sys.argv[1] in ('build','live','live-pathfix','live-remaining','contents','k110-ready','gates')
phase=sys.argv[1]; A.mkdir(parents=True,exist_ok=True)
assert W.is_dir() and 'task=U5' in (G/'owner').read_text() and ID in (G/'owner').read_text()
assert not (A/(phase+'-exit.json')).exists(),'never overwrite or rerun a phase'
env={'HOME':str(Path.home()),'PATH':'/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C','LC_ALL':'C',
 'TMPDIR':str(W/'tmp'),'EFS_TRANSPORT':'tcp','EFS_GIT_ID':ID,'EFS_GIT_DESCRIBE':'g'+ID[:12],
 'EFS_GIT_BRANCH':'u5-writer-settle','EFS_FUSE_PREFIX':str(W/'libfuse')}
(W/'tmp').mkdir(exist_ok=True)
(A/(phase+'-environment.json')).write_text(json.dumps(env,indent=2)+'\n')
(A/(phase+'-pid.json')).write_text(json.dumps(dict(pid=os.getpid(),path=str(W),source=ID)))
contaminated=threading.Event(); stop=threading.Event()
def snapshot(label):
 raw=subprocess.check_output(['ps','-eo','user,pid,ppid,pcpu,args'],text=True)
 with (A/(phase+'-overlap.log')).open('a') as f:f.write(str(time.time())+' '+label+'\n'+raw)
 suspect=[]
 for line in raw.splitlines()[1:]:
  fields=line.split(None,4)
  if len(fields)!=5:continue
  user,pid,ppid,cpu,args=fields
  if pid==str(os.getpid()):continue
  if not re.search(r'(?:^|[ /])(efsd|efs-fuse|make|gcc|cc1|cc1plus|make_test_summary|sanitizer_check)(?:[ .]|$)|tests/test_',args):continue
  try:cwd=os.readlink('/proc/'+pid+'/cwd')
  except OSError:cwd='UNREADABLE'
  if cwd.startswith(str(W)+'/') or str(W) in args:continue
  suspect.append(dict(pid=pid,user=user,args=args,cwd=cwd))
 gates=[str(p) for p in Path('/tmp').iterdir() if p!=G and re.search(r'(efs.*lock|six.*task|investigation.*gate|wave.*gate)',p.name,re.I)]
 if suspect or gates:
  contaminated.set()
  with (A/(phase+'-contamination.jsonl')).open('a') as f:f.write(json.dumps(dict(time=time.time(),processes=suspect,gates=gates))+'\n')
 return not contaminated.is_set()
def monitor():
 while not stop.wait(10):snapshot('during')
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def run(label,cmd,cwd=W,limit=900,extra=None):
 assert snapshot('before '+label),'foreign overlap: no qualification'
 e=dict(env,**(extra or {})); meta=dict(command=list(map(str,cmd)),cwd=str(cwd),environment=e,source=ID,start=time.time(),limit=limit)
 out=A/(label+'.log')
 with out.open('xb') as log:
  p=subprocess.Popen(meta['command'],cwd=cwd,env=e,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  meta['pid']=p.pid; meta['pgid']=p.pid
  try:rc=p.wait(timeout=limit)
  except subprocess.TimeoutExpired:
   meta['timeout']=True;os.killpg(p.pid,signal.SIGTERM)
   try:p.wait(timeout=30)
   except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
   rc=124
 meta.update(end=time.time(),returncode=rc,overlap=contaminated.is_set())
 (A/(label+'.json')).write_text(json.dumps(meta,indent=2)+'\n')
 if rc:raise RuntimeError(label+' failed rc='+str(rc))
 assert snapshot('after '+label),'foreign overlap: no qualification'
 return meta
def identity(label,tree):
 d={str(p.relative_to(tree)):sha(p) for p in [tree/'efsd',tree/'efs-fuse',tree/'efs-mgmt']}
 (A/(label+'-binary-hashes.json')).write_text(json.dumps(d,indent=2)+'\n')
 run(label+'-binary-version',[tree/'efsd','--version'],cwd=tree,limit=30)
def capture():
 # Traverse only known logs, never mounted clients, stores or copied sources.
 candidates=[]
 for root in W.glob('*combined-2k-*'):
  candidates.extend(root.glob('*.json'))
  if (root/'logs').is_dir():candidates.extend((root/'logs').rglob('*'))
 for mode in ('asan','tsan'):
  root=W/'tmp'/mode
  if root.is_dir():
   for directory,dirs,files in os.walk(root,followlinks=False):
    dirs[:]=[d for d in dirs if d not in ('build','tree','src','mnt','peer','mnt-cold','n1','n2','n3','n4')]
    candidates.extend(Path(directory)/f for f in files)
 for p in candidates:
  if not p.is_file() or p.suffix not in ('.log','.json','.tsv','.txt'):continue
  if p.stat().st_size>50*1024*1024:continue
  dest=A/'retained'/phase/p.relative_to(W);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
rc=1;err=''
try:
 assert snapshot('initial')
 mon=threading.Thread(target=monitor,daemon=True);mon.start()
 if phase=='build':
  assert sha(W/'source.tar.gz')==ARCHIVE
  for name in ('src','faults'):
   (W/name).mkdir();run('extract-'+name,['tar','-xzf',W/'source.tar.gz','-C',W/name])
  # Read-only historical dependency is copied; only the owned copy is patched.
  run('copy-libfuse',['cp','-a',Path.home()/'w123-deps-20261108-v2/libfuse',W/'libfuse'])
  pc=W/'libfuse/lib/pkgconfig/fuse3.pc';pc.write_text(re.sub(r'^prefix=.*$', 'prefix='+str(W/'libfuse'),pc.read_text(),flags=re.M))
  lib=W/'libfuse/lib/libfuse3.so.3.16.2';b=lib.read_bytes();old=str(Path.home()/'w123-deps-20261108-v2/libfuse/bin/fusermount3').encode();new=old.replace(b'/bin/',b'/xxx/');assert len(old)==len(new) and b.count(old)==1;lib.write_bytes(b.replace(old,new))
  (A/'libfuse-hashes.json').write_text(json.dumps({str(p.relative_to(W/'libfuse')):sha(p) for p in (W/'libfuse').rglob('*') if p.is_file()},indent=2)+'\n')
  run('compiler',['gcc','--version'],limit=30)
  run('build-all',['make','-j8','all'],cwd=W/'src')
  identity('ordinary',W/'src')
  run('build-faults',['make','-j8','EFS_FAULTS=1','efsd','efs-fuse','efs-mgmt'],cwd=W/'faults')
  identity('faults',W/'faults')
 elif phase in ('live','live-pathfix','live-remaining'):
  assert json.loads((A/'build-exit.json').read_text())['returncode']==0
  identity(phase+'-faults',W/'faults')
  prefix='' if phase=='live' else 'pathfix-'
  failures=[]
  for i in ((2,3) if phase=='live-remaining' else (1,2,3)):
   label=prefix+'combined-2k-'+str(i)
   root=W/label;tmp=W/'tmp'/(prefix+str(i));tmp.mkdir()
   try:
    run(label,['python3','tests/live/append_failover.py','--root',root,'--port','19500','--rel',W/'faults','--records','2000','--writers','4','--peer-writers','1','--lose-reserve-every','97','--lose-reserve-max','4','--failover','kill','--interval','4','--first-event','3','--down','5','--settle-before-fsync','--post-fsync'],cwd=W/'src',limit=600,extra={'TMPDIR':str(tmp)})
   except RuntimeError as ex:
    failures.append(repr(ex))
   # A prescribed later repetition is safe only after a completed report and
   # clean fixture, never after setup failure, timeout or retained processes.
   meta=json.loads((A/(label+'.json')).read_text())
   assert not meta.get('timeout') and not meta['overlap'],meta
   report=json.loads((root/'report.json').read_text());(A/(label+'-report.json')).write_text(json.dumps(report,indent=2)+'\n')
   assert not report.get('exception') and not report.get('cleanup_error'),report
   assert not any(os.path.ismount(root/name) for name in ('mnt','peer','mnt-cold'))
   processes=subprocess.check_output(['ps','-eo','pid,args'],text=True)
   assert not any(str(root) in line and re.search(r'(?:^|[ /])(efsd|efs-fuse)(?:[ ]|$)',line) for line in processes.splitlines()),'owned live process remains'
   if report['verdict']!='PASS' or report['integrity']!='PASS':failures.append(label+' verdict '+report['verdict'])
   assert len(report['writers'])==5 and all(w['acked']+w['failed']==400 for w in report['writers'])
   if not all(w['final_fsync_errno']==0 for w in report['writers']):failures.append(label+' final fsync failure')
   if len(report.get('post_recovery_fsync',[]))!=2 or not all(x['errno']==0 for x in report['post_recovery_fsync']):failures.append(label+' post fsync failure')
  assert not failures,failures
 elif phase=='contents':
  run('capture-contents',['python3',W/'capture_contents.py'],limit=180)
 elif phase=='k110-ready':
  prerequisite=W/'src/tests/faults/efsd';assert prerequisite.is_file()
  (A/'k110-ready-prerequisite.json').write_text(json.dumps(dict(path=str(prerequisite),sha256=sha(prerequisite),source=ID),indent=2)+'\n')
  run('k110-ready',['python3','tests/test_k110_barrier_history.py'],cwd=W/'src',limit=10)
 elif phase=='gates':
  assert json.loads((A/'build-exit.json').read_text())['returncode']==0
  # Each gate is independent; preserve all failures, never rerun one.
  failed=[]
  for label,cmd,extra,limit in [('make-test',['make','-j8','test'],{},1800),('k110-live',['python3','tests/test_k110_barrier_history.py'],{},10),('asan',['make','asan-check'],{'EFS_SAN_JOBS':'8','EFS_SAN_LOGDIR':str(W/'tmp/asan')},1800),('tsan',['make','tsan-check'],{'EFS_SAN_JOBS':'8','EFS_SAN_LOGDIR':str(W/'tmp/tsan')},1800)]:
   try:run(label,cmd,cwd=W/'src',limit=limit,extra=extra)
   except Exception as ex:failed.append(label+': '+repr(ex))
  assert not failed,failed
 rc=0
except BaseException as ex:err=repr(ex);print(err,flush=True)
finally:
 stop.set();capture()
 (A/(phase+'-exit.json')).write_text(json.dumps(dict(returncode=rc,error=err,source=ID,overlap=contaminated.is_set(),finished=time.time()),indent=2)+'\n')
sys.exit(rc)
