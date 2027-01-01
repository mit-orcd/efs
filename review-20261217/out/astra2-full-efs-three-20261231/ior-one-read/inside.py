"""Join direct ticket admissions to their client, handler and host observations.

Measurement stops at the host API. The proposal interval is the full call to
host_propose_wait_idx. Nothing is inferred about how it divides internally.
'call' weights every RPC once. 'ticket' counts each RPC for every ticket in it.
No absolute times on different hosts are compared.
"""
from pathlib import Path
from types import SimpleNamespace
import json
import sys
from submit_probe import TIMES, COUNTERS

HERE=Path(__file__).resolve().parent
for directory in (HERE/'lab',HERE.parent/'ior-rpc-split',HERE.parent/'lab'):
    if (directory/'trace.py').is_file():
        sys.path.insert(0,str(directory))
        break
else:
    raise RuntimeError('Missing ior-rpc-split analyzer scripts')
from results import write, generate
import summarize
import trace
import tails

LEADER='fcstor007'
ID=trace.KEY+['idx']
PATH='route session proposal proof finish'.split()
SUBTIMES='owner ri session_get owner_remote proof_session proof_ticket'.split()
DURATIONS=['submit']+PATH+SUBTIMES+['owner_other','shard_loop','proof_other']
COUNTS=[k for k in COUNTERS if k.endswith('_calls')]


def partition(r):
    stamps=[r[k] for k in TIMES]
    assert stamps==sorted(stamps) and stamps[0]>0 and r['idx']>0,r
    assert all(r[k]>=0 for k in COUNTERS)
    # This topology leads both groups locally. Check each request before
    # averaging. Retries, forwarding or missing calls would invalidate the join.
    assert 1<=r['shards']==r['bit_calls']<=r['n'],r
    assert r['owner_calls']==r['ri_calls']==r['session_get_calls']==1,r
    assert r['owner_remote_calls']==r['post_read_calls']==0,r
    assert r['proof_session_calls']==r['proof_ticket_calls']==r['n'],r
    v={k:b-a for k,a,b in zip(PATH,stamps,stamps[1:])}
    v['submit']=stamps[-1]-stamps[0]
    v.update({k:r[k+'_ns'] for k in SUBTIMES})
    v.update(owner_other=v['owner']-v['ri']-v['session_get']-v['owner_remote'],
             shard_loop=v['session']-v['owner'],
             proof_other=v['proof']-v['proof_session']-v['proof_ticket'])
    assert sum(v[k] for k in PATH)==v['submit']
    assert set(v)==set(DURATIONS) and min(v.values())>=0,(r,v)
    return v


def assemble(folder,tag):
    ev=folder/'evidence'
    base=ev/'fcstor003'/tag
    sessions=trace.mount_sessions(base)
    direct,extra=trace.servers(ev,tag,sessions)
    assert not extra
    submits={}
    indexes=set()
    for key,r in trace.trace_rows(ev/LEADER/tag/'admit-submit.tsv',ID+TIMES+COUNTERS):
        index=r['group'],r['idx']
        assert key not in submits and index not in indexes
        submits[key]=r
        indexes.add(index)
    assert submits.keys()==direct.keys()
    out=[]
    for rep in range(1,4):
        for key,c in trace.trace_rows(base/f'r{rep}'/'admit-client.tsv',trace.CLIENT):
            host,s=direct.pop(key)
            assert host==LEADER and s['rc']==0 and c['nid']==1
            r=submits.pop(key)
            v=partition(r)
            assert v['submit']==s['submit_ns']
            v.update({k:r[k] for k in ['n','group','shards']+COUNTS})
            out.append(dict(rep=rep,**v))
    assert not (submits or direct)
    return out


def totals(rows,tag,rep,weights,ctx):
    assert rows
    def count(k):return sum(r[k] for r in rows)
    tickets=count('n')
    shards=count('shards')
    reads=count('ri_calls')
    batches=[r for r in rows if r['n']>1]
    d=dict(transport=tag.split('-')[1],rep=rep,weights=weights,calls=len(rows),tickets=tickets,
           batches=len(batches),batch_reads=sum(r['ri_calls'] for r in batches),
           singles=len(rows)-len(batches),distinct_shard_checks=shards,
           **{k:count(k) for k in COUNTS},
           checks_per_rpc=round(shards/len(rows),6),reads_per_rpc=round(reads/len(rows),6),
           reads_per_ticket=round(reads/tickets,6),avg_read_us=round(count('ri')/reads/1000,6))
    weight=[r['n'] if weights=='ticket' else 1 for r in rows]
    denom=1000*sum(weight)
    weighted_checks=sum(w*r['shards'] for r,w in zip(rows,weight))
    d['weighted_checks_per_rpc']=round(weighted_checks/sum(weight),6)
    for field in DURATIONS:
        d[field+'_us']=round(sum(w*r[field] for r,w in zip(rows,weight))/denom,6)
    for field in ['submit','session','ri','proposal','proof']:
        ordered=sorted((r[field],w) for r,w in zip(rows,weight))
        for q in (50,95,99):
            goal=(sum(weight)*q+99)//100
            for ns,w in ordered:
                goal-=w
                if goal<=0:
                    d[f'{field}_p{q}_us']=ns/1000
                    break
    return {**d,**ctx}


def recheck(folder,dest):
    if not __debug__:raise RuntimeError('Enable assertions')
    opts=json.loads((folder/'options.json').read_text())
    assert opts['reps']==3 and opts['mixed']==0 and opts['legs']==['128-tcp-ib','128-rdma-pool']
    summarize.analyze(SimpleNamespace(folder=folder))
    trace.analyze(folder)
    tails.tails(folder)
    tables=generate([folder],dest)
    trials=tables['trials']
    assert len(trials)==6 and len({(r['rep'],r['checksum']) for r in trials})==3
    summary=[];buckets=[];by_group=[]
    for tag in opts['legs']:
        if 'tcp' in tag:
            assert all(r['calls']==r['tcp_info_samples'] for r in tables['tails'] if r['case']==tag)
        records=assemble(folder,tag)
        print(tag,len(records),'one-read admissions,',sum(r['n']>1 for r in records),'batches,',
              sum(r['shards'] for r in records),'distinct shards summed over all requests')
        selected=[t for t in trials if t['case']==tag]
        ctx={k:selected[0][k] for k in ('source','leader','members','shared','other_work')}
        for rep in (1,2,3,'all'):
            trial=[r for r in records if rep=='all' or r['rep']==rep]
            for weight in ('ticket','call'):
                d=totals(trial,tag,rep,weight,ctx)
                if rep!='all':
                    ref,=[r for r in selected if int(r['rep'])==rep]
                    assert int(ref['tickets'])==d['tickets']==65536
                    for key in ('calls','batches','singles'):
                        assert int(ref[key])==d[key]
                    k='submit_us' if weight=='ticket' else 'call_submit_us'
                    assert abs(float(ref[k])-d['submit_us'])<0.000002
                summary.append(d)
        for field in ('n','shards','shards_in_full_batches'):
            bands=((1,1),(2,8),(9,16),(17,24),(25,31),(32,32))
            if field=='shards_in_full_batches':
                bands=((1,18),(19,20),(21,22),(23,32))
            for low,high in bands:
                if field=='shards_in_full_batches':
                    group=[r for r in records if r['n']==32 and low<=r['shards']<=high]
                else:
                    group=[r for r in records if low<=r[field]<=high]
                if not group:continue
                d=totals(group,tag,'all','call',ctx)
                buckets.append(dict(field=field,low=low,high=high,
                    **{k:d[k] for k in ['transport','calls','tickets','distinct_shard_checks','checks_per_rpc',
                      'ri_calls','reads_per_rpc','avg_read_us','submit_us','session_us','ri_us',
                      'proposal_us','proof_us','submit_p95_us']},**ctx))
        for g in (0,2):
            group=[r for r in records if r['group']==g]
            by_group.append(dict(group=g,**totals(group,tag,'all','ticket',ctx)))
    write(dest/'submit.csv',summary)
    write(dest/'buckets.csv',buckets)
    write(dest/'by_group.csv',by_group)
    for r in summary:
        if r['rep']=='all':
            print(r['transport'],r['weights'],{k:r[k+'_us'] for k in ['submit',*PATH,'ri']})
    return summary


if __name__=='__main__':
    folder=Path(sys.argv[1]) if len(sys.argv)>1 else Path('rounds/one')
    dest=Path(sys.argv[2]) if len(sys.argv)>2 else Path('tables')
    recheck(folder,dest)
