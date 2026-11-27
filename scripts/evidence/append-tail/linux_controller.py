#!/usr/bin/env python3
"""Private coordinator: bounded K170 Linux build/fixture stages; no soak."""
import argparse,json,os,subprocess,sys,time,threading,shutil,hashlib
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('role',choices=['supervise','worker']);p.add_argument('--root',required=True);p.add_argument('--out',required=True);p.add_argument('--source',required=True);p.add_argument('--stage',choices=['integration-controls','timing-check','cleanup-check','rerun-failures','d4-check','extra-san','stage2','append-release','append-deadline','failover','append-copy','k129-diagnostic','fixture-build','postbuild-retry','postbuild','append-mounted','focused-san','build','fixtures','full','asan','tsan','mounted-normal','mounted-fault','fault-release','fault-deadline'],required=True);a=p.parse_args()
R=Path(a.root);O=Path(a.out);S=R/'normal';unit='efs-append-q26-'+hashlib.sha256(str(O).encode()).hexdigest()[:8]+'-'+a.stage
# Keep Unix safe-stop socket paths below sockaddr_un.sun_path.
attempt=hashlib.sha256((a.source+str(O)).encode()).hexdigest()[:8]
pid_limit=2048 if a.stage in ('timing-check','cleanup-check','rerun-failures','d4-check','stage2','append-release','append-deadline','failover','append-copy','k129-diagnostic','postbuild-retry','postbuild','append-mounted','full','asan','tsan','mounted-normal','mounted-fault','mounted-owner','fault-release','fault-deadline') else 256
assert (R/'OWNER').read_text().strip()=='efs-append-linux-qualification-20261126'
assert (R/'SOURCE').read_text().strip()==a.source
O.mkdir(parents=True,exist_ok=True)
limits={'integration-controls':120,'timing-check':240,'cleanup-check':600,'rerun-failures':1800,'d4-check':600,'extra-san':1200,'stage2':7200,'append-release':1230,'append-deadline':1230,'failover':3600,'append-copy':1200,'k129-diagnostic':150,'fixture-build':1800,'postbuild-retry':2400,'postbuild':2400,'append-mounted':1200,'focused-san':1200,'build':3600,'fixtures':2400,'full':5400,'asan':7200,'tsan':7200,'owner-build':3600,'mounted-normal':3600,'mounted-fault':3600,'mounted-owner':3600,'fault-release':1230,'fault-deadline':1230}
env=dict(os.environ,EFS_FUSE_PREFIX=os.environ.get('EFS_FUSE_PREFIX','/data1/efs/deps/libfuse'),EFS_SOURCE_COMMIT=a.source,EFS_GIT_ID=a.source[:12],EFS_GIT_DESCRIBE=a.source[:12]+'-append-qualification',EFS_GIT_BRANCH='qualify/append-linux',EFS_BUILD_JOBS='4',EFS_TEST_JOBS='4',EFS_SAN_JOBS='4',TMPDIR=str(R/'tmp'))
(R/'tmp').mkdir(exist_ok=True)
def record(name,value): (O/name).write_text(json.dumps(value,indent=2)+'\n')
def run(label,cmd,seconds,cwd=S,extra=None,expected=0):
 start=time.time();log=O/(label+'.log')
 with log.open('xb') as f:
  r=subprocess.run(['timeout','-k','10',str(seconds)]+cmd,cwd=cwd,env=dict(env,**(extra or {})),stdout=f,stderr=subprocess.STDOUT)
 row={'label':label,'command':cmd,'source':('da0e6577f23070013fe4261d9afc6f740c147a5a' if a.stage in ('owner-build','mounted-owner') else a.source),'seconds':time.time()-start,'exit':r.returncode,'expected_exit':expected,'log':str(log),'sha256':hashlib.sha256(log.read_bytes()).hexdigest()}
 with (O/'rows.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
 print(json.dumps(row),flush=True)
 if r.returncode!=expected: raise RuntimeError('failed '+label)
if a.role=='worker':
 lock=R/'accounting.lock';st=lock.stat();observer=S/'scripts/evidence/append-tail/cleanup'
 env.update(PYTHONPATH=str(observer)+(os.pathsep+env['PYTHONPATH'] if env.get('PYTHONPATH') else ''),QUAL_DISK_ROOT=str(R),QUAL_DISK_LOCK=str(lock),QUAL_DISK_DEV=str(st.st_dev),QUAL_DISK_INO=str(st.st_ino))
 record('cleanup-guard.json',{'python_sha256':hashlib.sha256((observer/'sitecustomize.py').read_bytes()).hexdigest(),'c_header_sha256':hashlib.sha256((S/'tests/test_tmpdir.h').read_bytes()).hexdigest(),'lock_dev':st.st_dev,'lock_ino':st.st_ino,'scanner_unchanged':True,'preload':False})
 cg=Path('/sys/fs/cgroup')/Path('/proc/self/cgroup').read_text().strip().split('::',1)[1].lstrip('/')
 actual={k:(cg/k).read_text().strip() for k in ('memory.max','pids.max')}
 actual['cpu_affinity']=sorted(os.sched_getaffinity(0))
 actual['cpu.max']=(cg/'cpu.max').read_text().strip() if (cg/'cpu.max').exists() else 'UNAVAILABLE'
 record(a.stage+'-containment.json',{'cgroup':str(cg),'limits':actual})
 assert actual['memory.max']=='8589934592' and actual['pids.max']==str(pid_limit)
 assert len(actual['cpu_affinity'])==4, 'four CPU affinity not enforced'
 record(a.stage+'-environment.json',{'source':a.source,'controller_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'uname':os.uname(),'env':{k:v for k,v in env.items() if k.startswith(('EFS_','QUAL_')) or k in ('TMPDIR','PYTHONPATH')},'started':time.time()})
 if a.stage=='integration-controls':
  # Additive devel tooling delta; preserve the full native run's source identity.
  for name in ('stage3_gh_capture','stage3_h_correlation'):
   run(name,[sys.executable,'tests/test_'+name+'.py'],30)
 elif a.stage=='timing-check':
  budgets={row.split('\t')[0]:float(row.split('\t')[1]) for row in (S/'tests/budgets.tsv').read_text().splitlines() if row and not row.startswith(('#','command\t'))}
  for name in ['k38_shared_chunk_pressure','stop_progress']:
   budget=budgets['python3 tests/test_'+name+'.py']
   for i in range(3):run(name+'-'+str(i+1),[sys.executable,'tests/test_'+name+'.py'],budget)
 elif a.stage=='cleanup-check':
  run('cleanup-controls',[sys.executable,'scripts/evidence/append-tail/check_cleanup_guard.py'],120)
  run('cleanup-no-lock-mutant',[sys.executable,'scripts/evidence/append-tail/check_cleanup_guard.py','Controls.test_directory_removal_waits'],30,extra={'QUAL_GUARD_MUTANT':'no-lock'},expected=1)
  budget=next(float(row.split('\t')[1]) for row in (S/'tests/budgets.tsv').read_text().splitlines() if row.startswith('python3 tests/posix/posix_expiry.py --private\t'))
  for i in range(3):run('expiry-'+str(i+1),[sys.executable,'tests/posix/posix_expiry.py','--private'],budget)
 elif a.stage=='k129-diagnostic':
  run('k129-diagnostic',[sys.executable,'scripts/evidence/append-tail/retain_k129.py',str(O/'k129-diagnostic')],60)
 elif a.stage=='fixture-build':
  run('fixture-build',['make','-j4','tests/faults/efsd'],1700)
 elif a.stage=='build':
  for name in ('normal','fault'):
   run(name+'-build',['make','-j4','all']+(['EFS_FAULTS=1'] if name=='fault' else []),1800,cwd=R/name)
   record(name+'-binaries.json',{f:hashlib.sha256((R/name/f).read_bytes()).hexdigest() for f in ('efsd','efs-fuse','efs-mgmt','efs-bench','libefs.a')})
 elif a.stage=='append-copy':
  run('append-copy',[sys.executable,str(S/'scripts/evidence/append-tail/mounted_prefix.py'),'--tree',str(S),'--root',str(R/('copy-work-'+attempt)),'--out',str(O/'append-copy'),'--copy-fault'],1100)
 elif a.stage=='append-mounted':
  run('append-mounted',[sys.executable,str(S/'scripts/evidence/append-tail/mounted_prefix.py'),'--tree',str(S),'--root',str(R/('append-work-'+attempt)),'--out',str(O/'append-mounted')],1100)
 elif a.stage=='extra-san':
  for mode,flag in [('asan','-fsanitize=address,undefined'),('tsan','-fsanitize=thread')]:
   bindir=R/('compiler-'+mode);bindir.mkdir(exist_ok=True)
   compiler=bindir/'cc';compiler.write_text('#!/bin/sh\nexec /usr/bin/gcc '+flag+' \"$@\"\n');compiler.chmod(0o755)
   record(mode+'-compiler.json',{'path':str(compiler),'sha256':hashlib.sha256(compiler.read_bytes()).hexdigest(),'text':compiler.read_text()})
   for name in ['pub_units','client_memory','append_cohort']:
    run(mode+'-'+name,[sys.executable,'tests/test_'+name+'.py'],60,extra={'CC':str(compiler),'PATH':str(bindir)+':'+os.environ['PATH']})
 elif a.stage=='focused-san':
  for mode,flag in [('asan','-fsanitize=address,undefined'),('tsan','-fsanitize=thread')]:
   for name in ['append_prepared','append_stage_order','append_extent','write_acceptance_gate']:
    run(mode+'-'+name,[sys.executable,'tests/test_'+name+'.py'],60,extra={'CC':'gcc '+flag})
 elif a.stage in ('fixtures','postbuild','postbuild-retry'):
  run(a.stage+'-candidate-controls',[sys.executable,'scripts/evidence/append-tail/check_candidate.py'],2200)
 elif a.stage=='full':run('full',['bash','scripts/make_test_summary.sh'],5300,extra={'EFS_TEST_TARGET':'test-all'})
 elif a.stage in ('d4-check','rerun-failures'):
  names=['d4_progress'] if a.stage=='d4-check' else ['resync_admission','soak_deep_phase','soak_deep_phase_only','soak_names_phase_only','soak_mtime_phase_only','soak_listing_phase_only','soak_roundtrip_phase_only','soak_names_launch','readindex_pair','host_outbox','raft_read_admission','kv_key_prefix','raft_ack_window','stage_evict_lru','sanitizer_gate','d4_progress']
  budgets={row.split('\t')[0]:float(row.split('\t')[1]) for row in (S/'tests/budgets.tsv').read_text().splitlines() if row and not row.startswith(('#','command\t'))}
  for name in names:
   budget=budgets['python3 tests/test_'+name+'.py']
   for i in range(3):run(name+'-'+str(i+1),[sys.executable,'tests/test_'+name+'.py'],budget)
 elif a.stage in ('asan','tsan'):run(a.stage,['bash','tests/sanitizer_check.sh',a.stage],7100,extra={'EFS_SAN_LOGDIR':str(O/a.stage)})
 elif a.stage=='stage2':
  run('stage2',[sys.executable,'scripts/qualify.py','run','--candidate',a.source,'--matrix','scripts/qualify_matrix.json','--topology','loopback-3','--port-base','19640','--private-port-base','19500','--out',str(O/'stage2'),'--work',str(R/('s2-'+attempt)),'--gates','identity,topology,b-checks,posix-core,posix-2client,posix-durability,e1-manifest,e2-client-stop','--allow','restart,remount'],7100)
 elif a.stage=='failover':
  for label,tree,flags in [('w52','normal',['--records','20000','--writers','4']),('stepdown','normal',['--records','8000','--writers','4','--failover','step-down','--interval','4','--first-event','3']),('lost','fault',['--records','2000','--writers','4','--peer-writers','1','--lose-reserve-every','97','--lose-reserve-max','4'])]:
   run(label,[sys.executable,'tests/live/append_failover.py','--rel',str(R/tree),'--root',str(R/('failover-'+label+'-'+attempt)),'--port','19700','--label',label]+flags,1100,cwd=R/tree)
 elif a.stage in ('fault-release','fault-deadline','append-release','append-deadline'):
  manifest={'source_id':a.source,'efs_faults':1,'binaries':{f:hashlib.sha256((R/'fault'/f).read_bytes()).hexdigest() for f in ('efsd','efs-fuse','efs-mgmt')}}
  record(a.stage+'-manifest.json',manifest)
  run(a.stage,[sys.executable,str(S/('scripts/evidence/append-tail/append_pressure.py' if a.stage.startswith('append-') else 'scripts/evidence/k170-linux/mounted_fault.py')),'run','--case',a.stage.split('-',1)[1],'--tree',str(R/'fault'),'--source-id',a.source,'--fault-manifest',str(O/(a.stage+'-manifest.json')),'--root',str(R/('w-'+attempt)),'--out',str(O),'--tag',a.stage,'--port',str(19820 if a.stage.endswith('-release') else 19830),'--case-seconds','1200'],1210,cwd=R)
 else:
  tree={'mounted-normal':'normal','mounted-fault':'fault','mounted-owner':'owner-full'}[a.stage]
  run(a.stage,[sys.executable,str(S/'scripts/evidence/k170-linux/mounted.py'),'--tree',str(R/tree),'--root',str(R/('w-'+attempt)),'--out',str(O),'--tag',a.stage,'--port',str({'mounted-normal':19880,'mounted-owner':19850,'mounted-fault':19860}[a.stage])],3300,cwd=R)
 record(a.stage+'-worker.json',{'status':'PASS','source':('da0e6577f23070013fe4261d9afc6f740c147a5a' if a.stage in ('owner-build','mounted-owner') else a.source)});sys.exit(0)
# Admission is repeated immediately before every stage. Never stop other work.
foreign=subprocess.run(['pgrep','-u',str(os.getuid()),'-af','make_test_summary|sanitizer_check|qualify.py|ior_scaling|efs-merge|candidate_run'],capture_output=True,text=True).stdout
foreign=[l for l in foreign.splitlines() if str(R) not in l and not l.startswith(str(os.getpid())+' ') and 'pgrep ' not in l]
if os.getloadavg()[0]>20:foreign.append('load above 20')
if foreign:record(a.stage+'-admission.json',{'status':'BUSY','foreign':foreign});sys.exit(75)
assert shutil.disk_usage(R).free>10*1024**3
lock=R/'accounting.lock'
try:
 fd=os.open(str(lock),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
except FileExistsError:pass
import stat
lock_st=lock.lstat()
assert stat.S_ISREG(lock_st.st_mode) and stat.S_IMODE(lock_st.st_mode)==0o600 and lock_st.st_uid==os.geteuid() and lock_st.st_nlink==1
faults=[];stop=threading.Event()
scanner=S/'scripts/evidence/k170-linux/disk_measure.py'
expected_scanner='0b2b63b316af38c087731c17b4c5d80608d0d628b70f83d4fea21f76f35d90a1'
assert hashlib.sha256(scanner.read_bytes()).hexdigest()==expected_scanner
# Canonicalize only trusted, already admitted native roots; never a mounted view.
evidence_root=Path(os.environ.get('QUAL_EVIDENCE_ROOT',str(Path.home()/'efs-artifacts/append-q26-node9901'))).absolute()
assert O==evidence_root or evidence_root in O.parents
extra_roots=[Path(x) for x in os.environ.get('QUAL_EXTRA_EVIDENCE_ROOTS','').split(os.pathsep) if x]
account_roots=[str(x.resolve(strict=True)) for x in (R,evidence_root,*extra_roots)]
assert len(account_roots)==len(set(account_roots))
assert all(shutil.disk_usage(x).free>10*1024**3 for x in account_roots)
record(a.stage+'-disk-policy.json',{'scanner_sha256':expected_scanner,'roots':account_roots,'deadline_seconds':15,'attempts':3,'aggregate_cap':20*1024**3,'free_floor':5*1024**3})
def measure_disk():
 for attempt in range(3):
  start=time.monotonic()
  q=subprocess.run([sys.executable,str(S/'scripts/evidence/append-tail/locked_scan.py'),str(lock),str(lock_st.st_dev),str(lock_st.st_ino),str(scanner)]+account_roots,capture_output=True,text=True,timeout=15)
  v=json.loads(q.stdout)
  if q.returncode==0 and v.get('status')=='OK':
   used=v['allocated_bytes'];assert isinstance(used,int) and used>=0
   assert used<20*1024**3,'20 GiB scratch/evidence bound'
   free=min(shutil.disk_usage(x).free for x in account_roots);assert free>5*1024**3,'5 GiB free floor'
   with (O/(a.stage+'-disk-samples.jsonl')).open('a') as f:f.write(json.dumps({'time':time.time(),'seconds':time.monotonic()-start,'bytes':used,'free':free,'excluded_mounts':v['excluded_mounts'],'kernel_excluded_mounts':v['kernel_excluded_mounts']})+'\n')
   return
  retry=q.returncode==75 and v.get('status')=='RETRY_MISSING' and 'allocated_bytes' not in v
  with (O/'guard-retries.jsonl').open('a') as f:f.write(json.dumps({'time':time.time(),'attempt':attempt+1,'exit':q.returncode,'result':v,'retryable_missing_file':retry})+'\n')
  if not retry or attempt==2:raise RuntimeError('physical disk accounting failed: '+str(v))
  if stop.wait(.05):return
 raise AssertionError('unreachable')
measure_disk() # Enforce cap before any workload starts.
def guard():
 while not stop.wait(3):
  try:measure_disk()
  except Exception as e:
   faults.append(repr(e));subprocess.run(['systemctl','--user','stop',unit],timeout=30);return
cmd=['systemd-run','--user','--wait','--pipe','--unit='+unit,'--setenv=EFS_FUSE_PREFIX='+env['EFS_FUSE_PREFIX'],'-p','Type=exec','-p','RuntimeMaxSec='+str(limits[a.stage]),'-p','MemoryMax=8G','-p','MemorySwapMax=0','-p','TasksMax='+str(pid_limit),'-p','KillMode=control-group','-p','TimeoutStopSec=10','taskset','-c',','.join(map(str,sorted(os.sched_getaffinity(0))[:4])),sys.executable,str(Path(__file__).resolve()),'worker','--root',str(R),'--out',str(O),'--source',a.source,'--stage',a.stage]
t=threading.Thread(target=guard,daemon=True);t.start()
try:
 with (O/(a.stage+'-supervisor.log')).open('xb') as f:r=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,timeout=limits[a.stage]+45)
except BaseException:
 subprocess.run(['systemctl','--user','stop',unit],timeout=30)
 raise
finally:stop.set();t.join(55)
assert not t.is_alive(), "guard did not terminate"
show=subprocess.check_output(['systemctl','--user','show',unit,'-p','ActiveState','-p','SubState','-p','Result','-p','ControlGroup'],text=True)
props=dict(l.split('=',1) for l in show.splitlines());group=props.get('ControlGroup','')
if (O/(a.stage+'-containment.json')).exists():group=json.loads((O/(a.stage+'-containment.json')).read_text())['cgroup'].removeprefix('/sys/fs/cgroup')
remaining=[]
if group:
 g=Path('/sys/fs/cgroup')/group.lstrip('/')
 if g.exists():
  for f in g.rglob('cgroup.procs'):remaining+=f.read_text().split()
mounts=[l for l in Path('/proc/self/mountinfo').read_text().splitlines() if str(R) in l]
record(a.stage+'-closure.json',{'exit':r.returncode,'unit':props,'remaining_pids':remaining,'mounts':mounts,'guard_failures':faults,'source':a.source})
assert not remaining and not mounts and not faults,'closure/guard failure'
sys.exit(r.returncode)
