import hashlib,json,os,pathlib,signal,subprocess,sys,threading,time
R=pathlib.Path('/data1/efs/evidence/devel-soak-build-20261122');S=R/'source';O=R/'logs';R=R/'attempt2';S=R/'source';O=R/'logs';R.mkdir();O.mkdir();S.mkdir();(R/'tmp').mkdir()
REV='08f70f62955a95ab5f14741da3462d860d71c45a';archive=R.parent/'source.tar'
assert hashlib.sha256(archive.read_bytes()).hexdigest()=='6e1c66546df6dd4e86718b2e96d0e51dfcccec8e2bb91f5659c504b93b46df70'
subprocess.run(['tar','-xf',str(archive),'-C',str(S)],check=True,timeout=30)
sys.path.insert(0,str(S/'scripts/evidence/cgroup-budget'));from store_inspection import inspect_store
cg=next(line.split(':',2)[2] for line in pathlib.Path('/proc/self/cgroup').read_text().splitlines() if line.startswith('0:'));C=pathlib.Path('/sys/fs/cgroup')/cg.lstrip('/')
assert (C/'memory.max').read_text().strip()==str(512*1024**2)
assert (C/'memory.swap.max').read_text().strip()=='0'
quota,period=map(int,(C/'cpu.max').read_text().split());assert quota==2*period
stop=threading.Event();abort=threading.Event();failures=[];samples=[]
def guard():
 while not stop.is_set():
  try:
   r=inspect_store(R);assert r.get('ok'),r;assert r['bytes']<=6*1024**3,r
   samples.append({'time':time.time(),'bytes':r['bytes'],'memory_current':int((C/'memory.current').read_text()),'memory_events':(C/'memory.events').read_text()})
   (R/'guard.json').write_text(json.dumps(samples[-32:],indent=2)+'\n')
  except BaseException as e:failures.append(repr(e));abort.set();return
  stop.wait(2)
thread=threading.Thread(target=guard,daemon=True);thread.start()
env=dict(os.environ,TMPDIR=str(R/'tmp'),EFS_GIT_ID=REV,EFS_GIT_DESCRIBE=REV,EFS_GIT_BRANCH='codex/latest-soak-candidate-20261122',EFS_BUILD_TIME='2026-11-22T22:41:37Z')
wrapper=R/'cc-serial';wrapper.write_text('#!/bin/sh\nexec flock -x '+str(R/'cc.lock')+' /usr/bin/gcc "$@"\n');wrapper.chmod(0o700)
budgets={line.split('\t')[0]:int(line.split('\t')[1]) for line in (S/'tests/budgets.tsv').read_text().splitlines() if line and not line.startswith('#') and line.split('\t')[1]!='budget_s'}
rows=[]
def run(name,args,limit,extra=None):
 begin=time.monotonic();reason=None
 with (O/(name+'.log')).open('xb') as log:
  p=subprocess.Popen(args,cwd=S,env={**env,**(extra or {})},stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  while p.poll() is None:
   if abort.is_set() or time.monotonic()-begin>=limit:
    reason='guard' if abort.is_set() else 'deadline';os.killpg(p.pid,signal.SIGKILL);p.wait(timeout=5);break
   time.sleep(.1)
 row={'name':name,'args':args,'exit':p.returncode,'seconds':time.monotonic()-begin,'deadline':limit,'stop_reason':reason,'sha256':hashlib.sha256((O/(name+'.log')).read_bytes()).hexdigest()};rows.append(row)
 (R/'results.json').write_text(json.dumps({'source':REV,'rows':rows,'guard_failures':failures,'complete':False},indent=2)+'\n');print(name,p.returncode,round(row['seconds'],2),flush=True)
 return p.returncode==0 and not reason and not abort.is_set()
try:
 assert run('build',['make','-j1','efsd','efs-fuse','efs-mgmt','tests/test_buf_memory_limit','tests/test_bufpool'],600),'build failed'
 for binary in ['efsd','efs-fuse','efs-mgmt']:assert run(binary+'-version',['./'+binary,'--version'],10)
 manifest={'source':REV,'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'binaries':{n:hashlib.sha256((S/n).read_bytes()).hexdigest() for n in ['efsd','efs-fuse','efs-mgmt']},'compiler':subprocess.check_output(['/usr/bin/gcc','--version'],text=True),'cgroup':cg,'memory_max':(C/'memory.max').read_text().strip(),'swap_max':(C/'memory.swap.max').read_text().strip(),'cpu_max':(C/'cpu.max').read_text().strip()}
 (R/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 tests=['test_txn_stack_frames.py','test_put_ticket_settle_apply.py','test_put_ticket_batch.py','test_put_ticket_rpc.py','test_apply_unsupported.py','test_submit_unknown_tag.py','test_session_combined_group.py','test_append_reserve_budget.py','test_cgroup_store_inspection.py']
 for name in tests:run(name,['python3','tests/'+name],budgets['python3 tests/'+name],{'CC':str(wrapper)} if name=='test_txn_stack_frames.py' else None)
 for name in ['test_buf_memory_limit','test_bufpool']:run(name,['./tests/'+name],budgets['./tests/'+name])
finally:
 stop.set();thread.join(timeout=6)
 result={'source':REV,'rows':rows,'guard_failures':failures,'complete':len(rows)==15,'verdict':'PASS' if len(rows)==15 and all(r['exit']==0 and not r['stop_reason'] for r in rows) and not failures else 'FAIL_OR_INCOMPLETE'}
 (R/'results.json').write_text(json.dumps(result,indent=2)+'\n');print(result['verdict'],flush=True)
 if result['verdict']!='PASS':sys.exit(1)
