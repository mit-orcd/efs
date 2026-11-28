#!/usr/bin/env python3
"""Bounded workload engine for an externally admitted private fixture.
No host discovery, deployment, mounting, daemon signalling or automatic retries.
Not a standalone launcher: the lifecycle owner must supply validated mount paths,
a fresh output directory, cgroup bounds and cleanup. See plan.json.
"""
from pathlib import Path
from workload_result import summarize
import concurrent.futures,json,os,signal,subprocess,sys,time

def bounded(args,log,seconds):
    with log.open('x') as f:
        p=subprocess.Popen(args,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
        try:rc=p.wait(timeout=seconds);timed_out=False
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL);rc=p.wait(timeout=5);timed_out=True
    return {'command':list(map(str,args)),'log':str(log),'exit':rc,'timeout':timed_out,'bound_seconds':seconds}

def commands(source,mount,peer,output,worker,seq):
    if worker is None:
        return [sys.executable,str(source/'tests/posix/posix_suite.py'),str(mount),
                '--filter','truncate_big_o_trunc_honest','--jobs','1',
                '--results',str(output/'truncate.tsv')]
    profiles=('publish','overwrite','namespace','attributes','sparse','unlink_open')
    return [sys.executable,str(source/'scripts/soak/workload.py'),'op',str(mount),str(peer),
            'enomem-private-%d'%worker,str(worker*25+seq%25),str(seq*4+worker),profiles[seq%6]]

def run(source,mount,peer,output,admitted=False):
    if not admitted:raise RuntimeError('requires external private-fixture admission')
    output.mkdir(exist_ok=False);start=time.monotonic();deadline=start+240
    def worker(w):
        rows=[]
        if w is None:
            time.sleep(20)
            rows.append(bounded(commands(source,mount,peer,output,None,0),output/'truncate.log',190))
        else:
            for seq in range(87,151):
                remaining=deadline-time.monotonic()
                if remaining<1:break
                rows.append(bounded(commands(source,mount,peer,output,w,seq),output/('w%d-%d.log'%(w,seq)),min(45,remaining)))
                if time.monotonic()+2>=deadline:break
                time.sleep(2)
        return {'worker':w,'rows':rows}
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        result=list(pool.map(worker,[0,1,2,3,None]))
    # Child exit0 is not success: soak operations encode failure in their JSON.
    (output/'commands.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def main(argv):
    import re
    if len(argv)!=5 or argv[0]!='--owned-campaign':raise RuntimeError('owned campaign arguments required')
    nonce=os.environ.get('EFS_CAMPAIGN_NONCE','')
    if not re.fullmatch('[0-9a-f]{32}',nonce):raise RuntimeError('missing campaign owner')
    cgroup=Path('/proc/self/cgroup').read_text().splitlines()
    if len(cgroup)!=1 or not cgroup[0].startswith('0::') or not cgroup[0].endswith('/efs-diag-'+nonce+'.service/workload'):
        raise RuntimeError('workload outside owned cgroup')
    source,mount,peer,out=map(Path,argv[1:]);result=run(source,mount,peer,out,admitted=True)
    summary=summarize(result,out);(out/'result.json').write_text(json.dumps(summary,sort_keys=True)+'\n')
    return 0 if summary['complete'] else 1

if __name__=='__main__':raise SystemExit(main(sys.argv[1:]))
