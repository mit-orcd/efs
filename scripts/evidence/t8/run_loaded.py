#!/usr/bin/env python3
"""T8 reproduction: probes start beside the full suite's disk-catalog phase.

Build first with the same EFS_GIT_ID (git rev-parse --short=12 HEAD):
make -j8 all efsd tests/faults/efsd tests/test_query_delta EFS_GIT_ID=...
Set TMPDIR to the task-owned scratch disk. Output belongs outside Git.
No sleep, raised test budget, or changed recipe; the recipe line is the hand-off.
"""
import argparse,datetime,hashlib,json,os,subprocess,threading,time
from pathlib import Path
parser=argparse.ArgumentParser(description="Five full make test runs with late disk-cost probes (T8).")
parser.add_argument('output',type=Path)
args=parser.parse_args()
os.chdir(Path(__file__).resolve().parents[3])
out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
source=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
env={k:v for k,v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_QUERY_DELTA_')) and k != 'EFS_TEST_SLOW'}
env.update(EFS_GIT_ID=source[:12])
def hashes():
 return {p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in ('efsd','efs-fuse','tests/faults/efsd','tests/test_query_delta')}
results=[]
for run in range(1,6):
 event=threading.Event();ready=[False]
 with (out/('full-%d.log'%run)).open('w') as log:
  log.write(json.dumps({'source':source,'start':datetime.datetime.now(datetime.timezone.utc).isoformat(),'binaries':hashes()})+'\n')
  log.write(subprocess.check_output(['uptime'],text=True));log.flush()
  start=time.monotonic()
  p=subprocess.Popen(['make','test','EFS_GIT_ID='+source[:12]],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env=env)
  def copy():
   for line in p.stdout:
    log.write(line);log.flush()
    if line.strip()=='./tests/test_query_catalog':ready[0]=True;event.set()
   event.set()
  thread=threading.Thread(target=copy);thread.start();event.wait()
  probes=[]
  with (out/('loaded-%d.log'%run)).open('w') as capture:
   capture.write(subprocess.check_output(['uptime'],text=True));capture.flush()
   if ready[0] and p.poll() is None:
    for command,limit in ((['python3','tests/test_k110_barrier_history.py'],7.0),(['./tests/test_query_delta'],3.5)):
     capture.flush();offset=capture.tell();before=hashes();begin=time.monotonic()
     rc=subprocess.call(command,stdout=capture,stderr=subprocess.STDOUT,env=dict(env,EFS_QUERY_DELTA_DIRS='1'))
     elapsed=time.monotonic()-begin;after=hashes()
     capture.flush()
     with open(capture.name) as transcript:
      transcript.seek(offset);output=transcript.read()
     completed=('query large delta: PASS' in output if command[0]=='./tests/test_query_delta' else any(line.startswith('K110 barrier history: fsync') and 'PASS' in line for line in output.splitlines())) and 'NOTRUN' not in output
     result={'command':command,'seconds':elapsed,'exit':rc,'limit':limit,'completed':completed,'full_active':p.poll() is None,'binaries_before':before,'binaries_after':after}
     result['pass']=rc==0 and completed and elapsed<=limit and result['full_active'] and before==after
     probes.append(result);capture.write('T8_TIMING '+json.dumps(result)+'\n');capture.flush()
  rc=p.wait();thread.join();elapsed=time.monotonic()-start
  log.write('\nFULL_EXIT=%d FULL_SECONDS=%.6f\n'%(rc,elapsed));log.flush()
 result={'run':run,'source':source,'full_exit':rc,'full_seconds':elapsed,'probes':probes,'pass':rc==0 and len(probes)==2 and all(r['pass'] for r in probes)}
 results.append(result);(out/'summary.json').write_text(json.dumps(results,indent=2)+'\n')
raise SystemExit(0 if all(r['pass'] for r in results) else 1)
