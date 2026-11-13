#!/usr/bin/env python3
"""Real daemon read-proof borrowing during orderly and forced handler drain.

Three private TCP members per case; no mounts or service stores. The fault file
parks a proof after admission or a real pair worker before its second read.
The ordinary case waits for the daemon's handler-drain progress record, releases
the barrier and demands one typed reply, connection close and orderly stop. The
forced case keeps the helper blocked and requires exit 3 from handler-drain,
with no durability/teardown phase reached. No scheduling sleeps prove ordering.
"""
from pathlib import Path
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from k33_daemons import Cluster, place_leaders

root=Path(__file__).resolve().parents[1]
work=Path(tempfile.mkdtemp(prefix='efs-read-proof-stop-',dir=os.environ.get('EFS_TEST_STORAGE_TMPDIR') or os.environ.get('TMPDIR')))
print('work:',work,flush=True)
keep=os.environ.get('EFS_TEST_KEEP')=='1'
client=work/'client'
subprocess.run(shlex.split(os.environ.get('CC','cc'))+[
    '-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),
    str(root/'tests/live/read_proof_shutdown_client.c'),str(root/'libefs.a'),
    '-pthread','-lm','-ldl','-libverbs','-o',str(client)],check=True)

def until(predicate,why,seconds=15):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end,why
        time.sleep(.01) # poll an explicit event, never infer ordering from elapsed time

def run(stage,forced):
    label=stage+('-forced' if forced else '-orderly')
    hold=work/(label+'.hold')
    ready=Path(str(hold)+'.ready')
    env=dict(os.environ,EFS_TRANSPORT='tcp',EFS_FAULT_GC_DISABLE='1')
    c=Cluster(work,label,[1,2,3],env)
    request=None
    try:
        target=1 if stage=='admitted' else 3
        for i in (1,2,3):
            extra={}
            if i==target:
                extra={'EFS_FAULT_READ_PROOF_HOLD':str(hold)}
                if forced:extra['EFS_FAULT_SHUTDOWN_TOTAL_MS']='6000'
            c.start(i,join=None if i==1 else 1,extra_env=extra)
        for i in (1,2,3):c.wait_log(i,r'raft-host: formed: 3 members')
        place_leaders(c,1)
        hold.write_text(stage+'\n')
        with (work/(label+'.client.log')).open('w') as log:
            request=subprocess.Popen([str(client),str(c.ports[target]),stage],stdout=log,stderr=subprocess.STDOUT)
            until(lambda:ready.exists(),f'{label}: read did not reach barrier\n'+c.log(target))
            assert request.poll() is None,'read returned while its barrier was held'
            daemon=c.procs[target]
            c.expect_exit(target)
            daemon.terminate()
            if forced:
                assert daemon.wait(timeout=10)==3,c.log(target)
                record=dict(line.split('=',1) for line in (c.dir/f'n{target}'/'log/efsd.exit').read_text().splitlines()[1:])
                assert record['outcome']=='forced' and record['phase']=='handler-drain',record
                assert all(record[k]=='not_reached' for k in ('put_sync','reclaim_journal','usage_flush')),record
                assert request.wait(timeout=5)==2,'forced exit must close the blocked RPC'
            else:
                until(lambda:'shutdown: waiting for ' in c.log(target),f'{label}: no handler drain wait')
                assert daemon.poll() is None and request.poll() is None
                if stage=='admitted':
                    assert 'relinquished leadership before handler drain' in c.log(target)
                hold.unlink()
                assert request.wait(timeout=10)==0,(work/(label+'.client.log')).read_text()
                assert daemon.wait(timeout=15)==0,c.log(target)
                record=dict(line.split('=',1) for line in (c.dir/f'n{target}'/'log/efsd.exit').read_text().splitlines()[1:])
                assert record['outcome']=='orderly' and record['rc']=='0',record
            c.procs.pop(target)
            print(label,record, 'PASS',flush=True)
    finally:
        hold.unlink(missing_ok=True)
        if request is not None and request.poll() is None:
            request.kill();request.wait()
        c.stop_all()

try:
    run('admitted',False)
    run('pair-helper',False)
    run('pair-helper',True)
except BaseException:
    print('FAIL: fixtures retained at',work,flush=True)
    raise
else:
    if not keep:shutil.rmtree(work)
    print('read-proof live shutdown: admitted publication, helper drain, forced no-teardown PASS',flush=True)
