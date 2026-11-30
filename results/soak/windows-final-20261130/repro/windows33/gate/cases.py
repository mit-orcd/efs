"""Owned root persistence lifecycle; exact original case runner and deadlines."""
import pathlib,sys,os,json,time,subprocess,traceback,hashlib
r=pathlib.Path(sys.argv[1]);sys.path.insert(0,str(r/'harness'))
from continuous_coverage import run_suite,parse_results,save
m=json.loads((r/'run.json').read_text());b=pathlib.Path(m['build_root']);base=r/'extended';pm=pathlib.Path(m['mount_prefix']+'persist-00');units=[]
def digest(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def call(cmd,timeout=60,cwd=None,check=True):
 p=subprocess.run(list(map(str,cmd)),capture_output=True,text=True,timeout=timeout,cwd=cwd)
 if check and p.returncode:raise RuntimeError(str(cmd)+': '+p.stdout[-600:]+p.stderr[-600:])
 return p
def allowed():
 try:
  leases=[json.loads((r/('client'+str(i))/'lease.json').read_text()) for i in range(2)]
  return time.monotonic()<m['admission_deadline_monotonic'] and all(x['allow_write'] is True and x['valid_until']>time.time() for x in leases) and not (r/'client0/drain.request').exists()
 except (OSError,ValueError,KeyError):return False
def mount(phase):
 assert allowed(),'admission refused before remount'
 unit=m['unit_prefix']+'persist-00-'+phase
 assert call(['systemctl','show',unit,'-p','LoadState','--value']).stdout.strip()=='not-found'
 units.append(unit);save(base/'persist-units.json',units)
 save(base/'active-persist.json',{'unit':unit,'mount':str(pm),'phase':phase,'closed':False})
 call(['systemd-run','--unit='+unit,'-p','MemoryMax=250M','-p','Restart=no','-p','KillMode=control-group','-p','StandardOutput=null','-p','StandardError=null','--setenv=EFS_TRANSPORT=tcp','python3',r/'harness/service.py',base,unit,'--continuous',b/'efs-fuse','127.0.0.1:19820',pm,'-f','-o','allow_other,nosuid,nodev'])
 end=time.monotonic()+30
 while call(['mountpoint','-q',pm],check=False).returncode:
  if time.monotonic()>=end:raise RuntimeError('persist mount startup deadline')
  if not allowed():raise RuntimeError('lease refused during mount')
  time.sleep(.2)
 call(['timeout','10','stat',pm],timeout=12);return unit
def stop(unit):
 p=call(['bash','scripts/client.sh','stop',pm],cwd=b,timeout=660,check=False)
 save(base/(unit+'-stop.json'),{'rc':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
 assert p.returncode==0,'persist clean stop failed'
 assert call(['mountpoint','-q',pm],check=False).returncode!=0,'persist mount remains'
 if call(['systemctl','show',unit,'-p','LoadState','--value']).stdout.strip()!='not-found':
  q=call(['systemctl','stop',unit],timeout=30,check=False)
  state=call(['systemctl','show',unit,'-p','ActiveState','-p','Result','-p','ExecMainStatus','-p','ControlGroup','-p','LoadState'],check=False)
  save(base/(unit+'-joined.json'),{'rc':q.returncode,'stdout':q.stdout,'stderr':q.stderr,'state':state.stdout})
  d=dict(x.split('=',1) for x in state.stdout.splitlines() if '=' in x)
  assert d.get('LoadState')=='not-found' or (q.returncode==0 and d.get('ActiveState')=='inactive' and d.get('Result')=='success' and d.get('ExecMainStatus')=='0'),d
 save(base/'active-persist.json',{'unit':unit,'mount':str(pm),'closed':True})
def stage(phase):
 assert allowed(),'admission refused before case'
 result=base/(phase+'.tsv');cmd=['setpriv','--reuid',str(m['fixture_uid']),'--regid',str(m['fixture_gid']),'--clear-groups','python3',r/'posix/posix_persist.py',pm,'--phase',phase,'--filter','many_files_in_one_dir','--timeout-s','60','--keep','--tag',m['case_tag'],'--results',result]
 env=dict(os.environ);env.pop('EFS_500_TIMING_DIR',None)
 if m['timed'] and phase=='prepare':env['EFS_500_TIMING_DIR']=str(r/'timing')
 receipt={'phase':phase,'command':list(map(str,cmd)),'env':env,'start':time.time(),'start_monotonic':time.monotonic(),'source':m['source'],'script_sha256':digest(r/'posix/posix_persist.py')}
 save(base/(phase+'-invocation.json'),receipt)
 rc=run_suite(list(map(str,cmd)),timeout=1200,env=env,allow_continue=allowed)
 receipt.update(rc=rc,end=time.time(),end_monotonic=time.monotonic(),runner_returned_after_original_worker_reap='UNKNOWN')
 save(base/(phase+'-runner.json'),receipt)
 assert rc in (0,1),('runner failed',rc)
 rows=parse_results(result);assert set(rows)=={'many_files_in_one_dir'},rows
 receipt['rows']=rows
 cg=next(x.split(':',2)[2] for x in pathlib.Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
 procs=[int(x) for x in (pathlib.Path('/sys/fs/cgroup')/cg.lstrip('/')/'cgroup.procs').read_text().split()]
 extra=sorted(set(procs)-{os.getpid(),os.getppid()})
 survivor=any('group still alive' in v[1] or 'groups still alive' in v[1] for v in rows.values())
 verified=not survivor and not extra
 receipt.update(runner_returned_after_original_worker_reap=verified,reap_evidence={'cgroup':cg,'processes':procs,'allowed_orchestrator_pids':[os.getpid(),os.getppid()],'unexpected_pids':extra,'surviving_group_row':survivor})
 save(base/(phase+'-result.json'),receipt)
 assert verified,'worker group reap unverified; no stop/remount/next-case admission'
 return receipt
def identity():
 result=base/'identity.json';cmd=['python3',r/'posix_identity.py',pm,r/'identity-probe','--results',result,'--tag',m['case_tag']]
 env=dict(os.environ);env.pop('EFS_500_TIMING_DIR',None)
 receipt={'phase':'identity','command':list(map(str,cmd)),'env':env,'start':time.time(),'start_monotonic':time.monotonic(),'script_sha256':digest(r/'posix_identity.py'),'source':m['source'],'runner_returned_after_original_worker_reap':'UNKNOWN'}
 save(base/'identity-invocation.json',receipt)
 rc=run_suite(list(map(str,cmd)),timeout=1200,env=env,allow_continue=allowed)
 receipt.update(rc=rc,end=time.time(),end_monotonic=time.monotonic());save(base/'identity-runner.json',receipt)
 raw=json.loads(result.read_text());assert raw['complete'] and raw['selected']==29 and len(raw['rows'])==29 and rc in (0,1)
 rows={x['case']:(x['result'],x['detail']) for x in raw['rows']};assert len(rows)==29
 cg=next(x.split(':',2)[2] for x in pathlib.Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
 procs=[int(x) for x in (pathlib.Path('/sys/fs/cgroup')/cg.lstrip('/')/'cgroup.procs').read_text().split()]
 extra=sorted(set(procs)-{os.getpid(),os.getppid()});verified=not extra
 receipt.update(rows=rows,runner_returned_after_original_worker_reap=verified,reap_evidence={'cgroup':cg,'processes':procs,'allowed_orchestrator_pids':[os.getpid(),os.getppid()],'unexpected_pids':extra})
 save(base/'identity-result.json',receipt);assert verified,'identity worker reap unverified; refuse next admission'
 return receipt
state={'state':'RUNNING','source':m['source'],'kind':'PERMISSION29_AND_TIMED500_CANDIDATE_DIAGNOSTIC_NOT24H','other_cases':'NOTRUN'}
try:
 assert os.geteuid()==0;assert allowed();pm.mkdir();unit=mount('prepare');state['identity']=identity();save(base/'state.json',state);state['prepare']=stage('prepare');save(base/'state.json',state)
 stop(unit);unit=mount('verify');state['verify']=stage('verify');save(base/'state.json',state)
 stop(unit);pm.rmdir();state['state']='COMPLETE'
except BaseException:
 state.update(state='HALTED',error=traceback.format_exc());raise
finally:save(base/'state.json',state)
