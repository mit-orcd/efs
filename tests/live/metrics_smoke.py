#!/usr/bin/env python3
"""Private normal TCP/O_DIRECT three-member functional metrics smoke.
Fresh --output required; retains all stores/logs. No performance acceptance.
"""
import argparse, json, os, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
import k33_daemons as k
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--mode',choices=('off','counters','sampled','full'),default='sampled')
a=p.parse_args();a.output=a.output.resolve();a.output.mkdir()
if not k.fuse_ok(): raise SystemExit('NOTRUN: FUSE unavailable')
k.EFSD=ROOT/'efsd'
env={key:value for key,value in os.environ.items() if not key.startswith('EFS_')}
env.update(EFS_TRANSPORT='tcp',EFS_METRICS=a.mode,EFS_IO_STATS='counters')
c=k.Cluster(a.output,'cluster',[1,2,3],env)
mounts=[]; result={'state':'FAIL','mode':a.mode}; owned=[]
def settings(name):return dict(env,EFS_METRICS_PATH=str(a.output/(name+'.json')))
def snapshot(path):
    end=time.monotonic()+8
    while time.monotonic()<end:
        try:
            data=json.loads(path.read_text());assert data['unavailable_threads']==0
            return data
        except (ValueError,FileNotFoundError):time.sleep(.05)
    raise AssertionError('snapshot unavailable: '+str(path))
try:
    for i in (1,2,3):
        c.start(i,join=None if i==1 else 1,extra_env=settings('n'+str(i)))
        owned.append(c.procs[i])
    c.wait_members((1,2,3),3)
    c.wait_voters((1,2,3),lambda n,v:k.voters_ok(n,v,3))
    writer=k.Mount(c,1,'write',env=settings('writer'));mounts.append(writer)
    reader=k.Mount(c,2,'read',env=settings('reader'));mounts.append(reader)
    payload=bytes(range(256))*16
    for i in range(128):
        with open(writer.path/f'file-{i}','xb',buffering=0) as f:
            assert f.write(payload)==len(payload);os.fsync(f.fileno())
        assert (reader.path/f'file-{i}').read_bytes()==payload
    time.sleep(2)
    if a.mode=='off':
        assert not list(a.output.glob('*.json'))
    else:
        w=snapshot(a.output/'writer.json');r=snapshot(a.output/'reader.json')
        ws={s['name']:s for s in w['stages']};rs={s['name']:s for s in r['stages']}
        for name in ('fuse.write','fuse.fsync','client.metadata_rpc'):
            assert ws[name]['calls']>0,name
        assert rs['fuse.read']['calls']>0
        servers=[snapshot(a.output/f'n{i}.json') for i in (1,2,3)]
        for stage in ('server.apply','server.propose','raft.log_sync','server.writer_run'):
            assert sum(next(s['calls'] for s in d['stages'] if s['name']==stage) for d in servers)>0,stage
        if a.mode=='counters':
            assert all(s['samples']==0 for d in [w,r]+servers for s in d['stages'])
        else:assert ws['fuse.write']['samples']>0
    result.update(state='PASS',files=128,verified_bytes=128*len(payload))
finally:
    for m in mounts:m.close()
    c.stop_all()
    result['daemon_exitcodes']=[p.poll() for p in owned]
    result['mount_exitcodes']=[m.p.poll() for m in mounts]
    result['mounts_remaining']=sum(m.mounted() for m in mounts)
    if any(x!=0 for x in result['daemon_exitcodes']+result['mount_exitcodes']) or result['mounts_remaining']:
        result['state']='FAIL_CLEANUP'
    with open(a.output/'result.json','x') as f:json.dump(result,f,indent=2)
assert result['state']=='PASS',result
print(json.dumps(result))
