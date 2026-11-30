"""Lifecycle-only supervisor for one unchanged original mtime case."""
import os,sys,pathlib,json,time,hashlib,traceback
r=pathlib.Path(sys.argv[1]);i=int(sys.argv[2]);assert i in (0,1)
sys.path.insert(0,str(r/'harness'))
from continuous_coverage import run_suite,parse_results,save
m=json.loads((r/'run.json').read_text());g=r/('client'+str(i));base=g/'mtime';base.mkdir();assert os.getuid()==1000 and os.getgid()==1000
cg=next(x.split(':',2)[2] for x in pathlib.Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'));cgpath=pathlib.Path('/sys/fs/cgroup')/cg.lstrip('/')/'cgroup.procs';seen={}
def allowed():
 try:
  lease=json.loads((g/'lease.json').read_text())
  return time.monotonic()<m['admission_deadline_monotonic'] and lease['allow_write'] is True and lease['valid_until']>time.time() and not (g/'drain.request').exists()
 except (OSError,ValueError,KeyError):return False
# Read-only ownership receipts on the existing supervisor's250ms admission callback.
# No worker env hooks, phase collectors, profiling or case edits.
def admitted_and_observed():
 for pid in cgpath.read_text().split():
  if pid in seen:continue
  p=pathlib.Path('/proc')/pid
  try:
   argv=p.joinpath('cmdline').read_bytes().decode().split('\0');status=p.joinpath('status').read_text();uid=next(x.split()[1:] for x in status.splitlines() if x.startswith('Uid:'))
   seen[pid]={'pid':int(pid),'argv':argv,'uids':uid,'observed':time.time(),'stat':p.joinpath('stat').read_text()}
  except OSError:pass
 return allowed()
receipt={'source':m['source'],'group':i,'supervisor_pid':os.getpid(),'uid':os.getuid(),'gid':os.getgid(),'selected':1,'case':'mtime_monotonic_many_writes','case_timeout_seconds':15,'outer_original_seconds':1200,'cgroup':cg,'ready':time.time()}
save(base/'ready.json',receipt)
try:
 while not (r/'mtime-release.json').exists():
  assert allowed(),'admission revoked before concurrent release';time.sleep(.01)
 receipt['release']=json.loads((r/'mtime-release.json').read_text())
 script=pathlib.Path(m['build_root'])/'tests/posix/posix_suite.py';result=base/'mtime.tsv'
 cmd=['python3',str(script),str(g/'mount-a'),'--filter','mtime_monotonic_many_writes','--suite','core','--timeout-s','15','--jobs','1','--results',str(result),'--keep','--tag','mtime-group'+str(i)]
 env=dict(os.environ);assert not any(k in env for k in ['EFS_RPC_PROF','EFS_500_TIMING_DIR','EFS_POSIX_DEEP_TRACE','EFS_POSIX_SPAWN_PID'])
 receipt.update(command=cmd,script_sha256=hashlib.sha256(script.read_bytes()).hexdigest(),start=time.time(),start_monotonic=time.monotonic())
 save(base/'invocation.json',receipt)
 rc=run_suite(cmd,timeout=1200,env=env,allow_continue=admitted_and_observed)
 rows=parse_results(result);receipt.update(rc=rc,end=time.time(),end_monotonic=time.monotonic(),rows=rows,observed_processes=list(seen.values()))
 assert rc in (0,1) and set(rows)=={'mtime_monotonic_many_writes'},rows
 remaining=[int(x) for x in cgpath.read_text().split() if int(x) not in {os.getpid(),os.getppid()}]
 survivor=any('group still alive' in v[1] or 'groups still alive' in v[1] for v in rows.values())
 receipt.update(allowed_orchestrator_pids=[os.getpid(),os.getppid()],remaining_cgroup_pids=remaining,runner_returned_after_original_worker_reap=not remaining and not survivor)
 assert not remaining and not survivor,'worker reap unverified'
 receipt['complete']=True
except BaseException:
 receipt.update(complete=False,error=traceback.format_exc());raise
finally:save(base/'result.json',receipt)
