#!/usr/bin/env python3
"""T3 intel2-only runner. Invoke under the six-task lock, inside ~/efs-t3/.
Usage: run.py build TREE | gates TREE | live TREE | pairs BASE FIX
Raw logs/exit codes stay in ~/efs-artifacts/t3-20261114/; TMPDIR is owned.
No timeout/budget overrides. Monitor timed waits schedule observation only.
A performance verdict additionally requires manual all-user overlap review.
"""
import json, os, subprocess, sys, threading, time
from pathlib import Path
HOME=Path.home(); OWN=HOME/'efs-t3'; ART=HOME/'efs-artifacts/t3-20261114'
OWNER='T3 codex/t3-k136-site4-20261114 chat=01a1dd0d-5714-7fb3-9353-179e8685ffc8 owner=maik'
assert Path('/tmp/efs-six-tasks-20261114-intel2.lock/owner').read_text().strip()==OWNER
assert subprocess.check_output(['hostname'],text=True).strip()=='intel2'
ART.mkdir(parents=True,exist_ok=True)
os.environ['TMPDIR']=str(OWN/'tmp'); (OWN/'tmp').mkdir(exist_ok=True)

def tree(name):
    p=(OWN/name).resolve(); assert p.parent==OWN and p.is_dir(); return p

def observation(f):
    f.write(f'\nTIME {time.time()}\n'); f.flush()
    for cmd in (['uptime'],['ps','-eo','user,pid,ppid,stat,etime,pcpu,pmem,args'],['findmnt'],['ss','-lntup'],['free','-h']):
        subprocess.run(cmd,stdout=f,stderr=f,check=True)

def run(name,cwd,cmd):
    with (ART/(name+'.log')).open('w') as f:
        f.write(json.dumps({'cwd':str(cwd),'argv':cmd})+'\n'); f.flush()
        rc=subprocess.run(cmd,cwd=cwd,stdout=f,stderr=subprocess.STDOUT).returncode
    (ART/(name+'.rc')).write_text(str(rc)+'\n');return rc

def parallel(name,cwd,n,cmd):
    results=[None]*n
    def one(i):results[i]=run(f'{name}-{i+1}',cwd,cmd)
    threads=[threading.Thread(target=one,args=(i,)) for i in range(n)]
    for t in threads:t.start()
    for t in threads:t.join()
    assert results==[0]*n,results
    for i in range(n):assert 'NOTRUN' not in (ART/f'{name}-{i+1}.log').read_text()

phase=sys.argv[1]
if phase=='build':
    name=sys.argv[2];p=tree(name)
    for label,cmd in [('all',['make','-j8','all']),('efsd',['make','-j8','efsd']),('faults',['make','-j8','tests/faults/efsd'])]:
        assert run(name+'-'+label,p,cmd)==0,label
elif phase=='gates':
    name=sys.argv[2];p=tree(name)
    for label,cmd in [('test',['make','test']),('recipe',['python3','tests/test_make_test_recipe.py']),('settings',['python3','scripts/gen_settings.py','--check'])]:
        assert run(name+'-'+label,p,cmd)==0,label
elif phase=='live':
    name=sys.argv[2];p=tree(name)
    for mode in ['churn','touch','both']:
        parallel(name+'-'+mode,p,4,['python3','tests/test_k136_utimens_lanes.py','90',mode])
    parallel(name+'-digest',p,3,['python3','tests/test_k136_replica_digest.py'])
elif phase=='pairs':
    base,fix=sys.argv[2:4];tree(base);tree(fix)
    # No build, sanitizer or other test runs may overlap this phase.
    stop=threading.Event()
    def monitor():
        with (ART/'pairs-host.log').open('w') as f:
            while not stop.is_set():
                observation(f);stop.wait(1) # sampling schedule, no workload retry
    t=threading.Thread(target=monitor);t.start()
    try:
        for pair in range(1,5):
            order=[base,fix] if pair%2 else [fix,base]
            for name in order:
                rc=run(f'pair-{pair}-{name}',tree(name),['python3','tests/test_k136_utimens_lanes.py','90','churn'])
                # A divergent baseline can still supply its acknowledged
                # pair count. Never classify its correctness as PASS.
                assert rc in (0,1),rc
                text=(ART/f'pair-{pair}-{name}.log').read_text()
                assert 'K136 utimens:' in text and 'NOTRUN' not in text
                if name==fix:assert rc==0,text[-2000:]
    finally:stop.set();t.join()
else:raise SystemExit('unknown phase')
(ART/(phase+'-'+sys.argv[2]+'.done')).write_text('done\n')
