"""Local native semantic check; not Windows/EFS performance or acceptance."""
from pathlib import Path
import json,os,subprocess,sys,tarfile,tempfile,time
b=Path(__file__).resolve().parent;out=b/'native-check';out.mkdir(exist_ok=True);src=out/'original';src.mkdir(exist_ok=True)
archive=b.parent/'implementation/source-4e655404b7bf.tar'
with tarfile.open(archive) as t:
    for name in ['posix_persist.py','posix_suite.py']:(src/name).write_bytes(t.extractfile('tests/posix/'+name).read())
from decode_timing import decode
report={'scope':'local native semantic/selftest only; not EFS/Windows performance','runs':[]}
with tempfile.TemporaryDirectory(prefix='efs500-native-') as tmp:
    for kind,script in [('baseline',src/'posix_persist.py'),('timed',b/'overlay/posix_persist.py')]:
        mount=Path(tmp)/kind;mount.mkdir();trace=out/(kind+'-traces');env=os.environ.copy();env.pop('EFS_500_TIMING_DIR',None)
        for phase in ['prepare','verify']:
            if kind=='timed' and phase=='prepare':env['EFS_500_TIMING_DIR']=str(trace)
            else:env.pop('EFS_500_TIMING_DIR',None)
            cmd=[sys.executable,str(script),str(mount),'--phase',phase,'--filter','many_files_in_one_dir','--timeout-s','60','--keep','--tag','native-check','--results',str(out/(kind+'-'+phase+'.tsv'))]
            start=time.monotonic();p=subprocess.run(cmd,capture_output=True,env=env,timeout=75)
            (out/(kind+'-'+phase+'.stdout')).write_bytes(p.stdout);(out/(kind+'-'+phase+'.stderr')).write_bytes(p.stderr)
            report['runs'].append({'kind':kind,'phase':phase,'returncode':p.returncode,'wall_s':time.monotonic()-start,'argv':cmd})
            assert p.returncode==0,(kind,phase,p.stdout,p.stderr)
    decoded=[decode(p) for p in (out/'timed-traces').glob('worker-*.bin')];assert len(decoded)==1
    worker=decoded[0];assert worker['attempted_file_opens']==500 and worker['completed_file_closes']==500 and not worker['overflow'] and not worker['inflight'] and not worker['error_events']
    assert worker['stages']['buffered_write']['count']==500 and worker['stages']['dir_fsync']['count']>=1
    report['timed_worker_summary']={k:v for k,v in worker.items() if k!='events'}
# Synthetic blocked operation: original _run_pool performs its own timeout/group reap.
sys.path.insert(0,str(src));import posix_suite
trace=out/'forced-timeout-traces';live=[];children=[];verdicts=[]
code="import sys,time;sys.path.insert(0,"+repr(str(b))+ ");from timing500 import Trace;t=Trace("+repr(str(trace))+",'synthetic_worker',{'purpose':'native forced-timeout marker selftest, not a real file close'});t.call('context_close',7,time.sleep,30)"
def spawn(name,payload):
    result=str(out/'synthetic-result');Path(result).write_text('')
    p=subprocess.Popen([sys.executable,'-c',code],start_new_session=True);children.append(p);return p,result
stuck,left=posix_suite._run_pool([('synthetic-close',1,None)],1,spawn,lambda *r:verdicts.append(r) or False,live=live)
assert stuck is None and not left and not live and all(p.poll() is not None for p in children)
assert verdicts[0][1]=='FAIL' and 'timeout after 1s' in verdicts[0][2]
forced=decode(next(trace.glob('synthetic_worker-*.bin')))
assert forced['last_inflight']['stage']=='context_close' and forced['last_inflight']['index']==7 and forced['completed_file_closes']==0
report['forced_timeout']={'verdicts':verdicts,'all_children_reaped':True,'live_registry_empty':True,'last_inflight':forced['last_inflight'],'overflow':forced['overflow']}
report['verdict']='PASS'
(out/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'verdict':'PASS','runs':report['runs'],'forced_timeout':report['forced_timeout']}))
