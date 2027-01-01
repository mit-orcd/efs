"""Check a separate split-leader mounted write and fresh read on each transport."""
from pathlib import Path
import csv, json, sys
folder=Path(sys.argv[1]) if len(sys.argv)>1 else Path('rounds/xp')
ev=folder/'evidence'
events=[json.loads(s) for s in (ev/'fcstor003/events.jsonl').read_text().splitlines()]
assert not any('invalid' in e or 'failure' in e or e.get('rc',0) or e.get('detached')==False for e in events)
assert (ev/'member-checks.txt').read_text().count('shutdown: outcome=orderly rc=0')==6
assert (ev/'binary.sha256').read_bytes()==(folder.parent/'one/evidence/binary.sha256').read_bytes()
for tag in ['128-tcp-ib','128-rdma-pool']:
    arm=[e for e in events if e['tag']==tag]
    assert len([e for e in arm if 'completed' in e])==1
    assert len([e for e in arm if e.get('success')])==1
    assert len([e for e in arm if e.get('detached')])==2
    assert len([e for e in arm if e.get('status')=='final'])==3
    views=[e['view'] for e in arm if 'view' in e]
    assert len(views)==4 and all(v==views[0] and v['leaders']==[0,1] for v in views)
    digests=[e['sha256'] for e in arm if 'sha256' in e]
    assert len(digests)==2 and digests[0]==digests[1] and len(set(digests[0]))==6
    def read(f):
        if not f.exists():return []
        with f.open() as stream:return list(csv.DictReader(stream,delimiter='\t'))
    # The lane follower and the leader each log a forwarded admission.
    # Match both to the client and require only the leader to prove the owner.
    def key(r):
        return (r['uuid'],int(r['epoch']),int(r['seq']),int(r['n']),int(r['group'])&127)
    client={}
    for r in read(ev/'fcstor003'/tag/'admit-client.tsv'):
        assert key(r) not in client and not int(r['attempt']) and not int(r['lost'])
        client[key(r)]=views[0]['ids'].index(int(r['nid']))
    assert sum(k[3] for k in client)==768
    hosts=('fcstor007','fcstor008','fcstor005')
    samples={}
    rows=[]
    for h in ('fcstor007','fcstor008','fcstor005'):
        assert int((ev/h/tag/'member.exit').read_text())==0
        server={}
        for r in read(ev/h/tag/'admit-server.tsv'):
            k=key(r)
            assert k in client and k not in server and int(r['rc'])==0
            assert int(r['member'])==int(r['group'])>>7
            server[k]=r
        for r in read(ev/h/tag/'admit-submit.tsv'):
            k=key(r)
            packet=server.pop(k)
            assert packet['group']==r['group']
            assert int(r['finish'])-int(r['begin'])==int(packet['submit_ns'])
            samples[k,h]={**{f:int(v) for f,v in r.items() if f!='uuid'},'host':h}
        assert not server
    forwards=0
    for k,ix in client.items():
        group=k[-1]
        assert group in (0,2)
        leader=hosts[group//2]
        r=samples.pop((k,leader))
        if hosts[ix]!=leader:
            relay=samples.pop((k,hosts[ix]))
            assert relay['group']==group and relay['idx']==r['idx']
            assert not any(relay[f] for f in ('owner_calls','ri_calls','owner_remote_calls','session_get_calls','bit_calls','post_read_calls','proof_session_calls','proof_ticket_calls'))
            assert r['group']==group|128
            forwards+=1
        else:
            assert r['group']==group
        rows.append({**r,'group':group})
    assert not samples
    print(tag,forwards,'forwarded once')
    assert sum(r['n'] for r in rows)==768
    for r in rows:
        assert r['group'] in (0,2) and r['host']==('fcstor007','fcstor008')[r['group']//2]
        assert r['idx'] and r['owner_calls']==1 and r['owner_remote_calls']+r['ri_calls']==1 and not r['post_read_calls']
        assert r['proof_session_calls']==r['proof_ticket_calls']==r['n']
        assert r['session_get_calls']==r['ri_calls'] and r['bit_calls']==r['shards']*r['ri_calls']
    for remote in (0,1):
        subset=[r for r in rows if r['owner_remote_calls']==remote]
        batches=[r for r in subset if r['n']>1]
        assert any(r['shards']>1 for r in batches)
        print(tag, 'remote' if remote else 'local',len(subset),'admissions',sum(r['n'] for r in subset),'tickets',len(batches),'batches',sum(r['shards']>1 for r in batches),'multi-shard',max(r['shards'] for r in batches),'max distinct shards')
