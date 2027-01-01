"""Join the client request, the submitting handler, replication and all three applies.

The handler and leader replica use one monotonic clock. No inter-host timestamps
are compared. Rates and the outer RPC partition are computed by ior-rpc-split.
Run under Python with assertions enabled.
"""
from pathlib import Path
import csv
import json
import sys
from commit_rows import read_leg, ordered
from submit_probe import TIMES, COUNTERS

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'lab' if (HERE/'lab').exists() else HERE.parent/'ior-rpc-split'))
import trace
from results import readcsv, write, generate
from types import SimpleNamespace
import summarize
import tails

ID='uuid epoch seq n group idx term'.split()
APPLY_TIME='entry_ns begin_ns begun_ns dispatch_ns dispatched_ns end_ns ended_ns exit_ns'.split()
APPLY_COST='session_ns ticket_get_ns lane_seq_ns stream_count_ns prefix_scan_ns kv_batch_ns'.split()
APPLY='group index term n rc ret'.split()+APPLY_TIME+APPLY_COST
LEADER='fcstor007'
PEERS=('fcstor008','fcstor005')
PATH='route session propose_to_append to_send send_to_ack ack_to_commit commit_to_apply apply after_apply proof finish'.split()
THREAD='route session hold_setup hold mutex admission append publish coalesce release_wait relock durable_publish nested_release verdict_wait verdict_lookup proof finish'.split()
SESSION='ri_start ri_lock ri_queue_sleep ri_quorum_sleep ri_apply_sleep ri_ready_sleep ri_other session_get owner_remote owner_other shard_loop'.split()
MUTATE='apply_begin apply_session apply_ticket_get apply_lane_seq apply_stream_count apply_prefix_scan apply_kv_batch dispatch_other apply_end apply_other'.split()
DURATIONS=tuple(dict.fromkeys(['submit']+PATH+THREAD+['owner','ri']+SESSION+['proof_session','proof_ticket','proof_other','dispatch']+MUTATE+
    'wal_write to_fdatasync fdatasync post_commit_sync after_both pre_ack_sync_overlap'.split()+
    [h+'_'+f for h in PEERS for f in ('write','to_sync','sync','apply')]))


def read_apply(file):
    records={}
    with file.open() as f:
        data=csv.reader(f,delimiter='\t')
        assert next(data)==APPLY
        for row in data:
            assert len(row)==len(APPLY)
            a=dict(zip(APPLY,map(int,row)))
            key=a['group'],a['term'],a['index']
            assert key not in records and a['rc']==a['ret']==0, (file,key,a)
            ordered(a,' '.join(APPLY_TIME),file)
            assert all(a[k]>=0 for k in APPLY_COST)
            assert sum(a[k] for k in APPLY_COST)<=a['dispatched_ns']-a['dispatch_ns']
            records[key]=a
    return records


def span(r, first, last):
    return r[last]-r[first]


def partition(r, log, ap):
    """Two exact partitions of submit. Never add one partition to another."""
    # An already open sync hold takes the shorter quiet==2 branch.
    # Its release and publication are observable only as one interval.
    nested=('sync0','sync1','relock1')
    missing=tuple(k for k in TIMES if not r[k])
    assert missing in ((),nested), (r['idx'],missing)
    ordered(r,' '.join(k for k in TIMES if k not in missing),r['idx'])
    assert r['shards']==r['owner_calls']==r['session_get_calls']==r['ri_calls']
    assert 1<=r['shards']<=r['n'] and not r['owner_remote_calls']
    assert r['ri_apply_sleeps']<=r['ri_sleeps']
    assert all(r[k]>=0 for k in COUNTERS)
    assert r['append0']<=log['append0']<=log['append1']<=r['append1']<=log['send']
    assert log['apply0']<=ap['entry_ns']<=ap['exit_ns']<=log['apply1']<=r['applied']
    assert (r['n'],r['group'],r['term'],r['idx'])==(ap['n'],ap['group'],ap['term'],ap['index'])
    v=dict(submit=r['finish']-r['begin'])
    names=[name for name in THREAD if name!='nested_release']
    v.update({name:r[b]-r[a] if r[b] and r[a] else 0 for name,a,b in zip(names,TIMES,TIMES[1:])})
    v['nested_release']=r['verdict0']-r['held_end'] if missing else 0
    v.update(propose_to_append=log['append1']-r['proposal0'],
             to_send=log['send']-log['append1'],send_to_ack=span(log,'send','ack'),
             ack_to_commit=span(log,'ack','commit'),commit_to_apply=span(log,'commit','apply0'),
             apply=span(log,'apply0','apply1'),after_apply=r['proof0']-log['apply1'])
    v.update({k:r[k+'_ns'] for k in ['owner','ri','session_get','owner_remote','proof_session','proof_ticket']+SESSION[:6]})
    v.update(ri_other=v['ri']-sum(v[k] for k in SESSION[:6]),
             owner_other=v['owner']-v['ri']-v['session_get']-v['owner_remote'],
             shard_loop=v['session']-v['owner'],
             proof_other=v['proof']-v['proof_session']-v['proof_ticket'])
    v.update(dispatch=span(ap,'dispatch_ns','dispatched_ns'),
             apply_begin=span(ap,'begin_ns','begun_ns'),apply_end=span(ap,'end_ns','ended_ns'))
    v.update({'apply_'+k[:-3]:ap[k] for k in APPLY_COST})
    v['dispatch_other']=v['dispatch']-sum(ap[k] for k in APPLY_COST)
    v['apply_other']=v['apply']-v['apply_begin']-v['apply_end']-v['dispatch']
    v.update(wal_write=span(log,'write0','write1'),
             to_fdatasync=span(log,'write1','sync0'),fdatasync=span(log,'sync0','sync1'),
             post_commit_sync=max(0,log['sync1']-log['commit']),
             after_both=log['apply0']-max(log['sync1'],log['commit']),
             pre_ack_sync_overlap=max(0,min(log['sync1'],log['ack'])-max(log['sync0'],log['send'])))
    for h in PEERS:
        for field in ('write','to_sync','sync'):
            v[h+'_'+field]=log[h+'_'+field+'_ns']
    for ks,whole in [(THREAD,'submit'),(PATH,'submit'),(SESSION,'session'),(MUTATE,'apply')]:
        assert sum(v[k] for k in ks)==v[whole],(ks,v)
    assert min(v.values())>=0,(r,v)
    return v


def assemble(folder, tag):
    ev=folder/'evidence'
    logs=read_leg(ev,tag)
    app={h:read_apply(ev/h/tag/'admit-apply.tsv') for h in (LEADER,*PEERS)}
    for h,a in app.items():
        assert a.keys()==logs.keys(),(tag,h,len(a),len(logs))
    base=ev/'fcstor003'/tag
    sessions=trace.mount_sessions(base)
    direct,extra=trace.servers(ev,tag,sessions)
    assert not extra
    submits={}
    for key,r in trace.trace_rows(ev/LEADER/tag/'admit-submit.tsv',ID+TIMES+COUNTERS):
        assert key not in submits
        submits[key]=r
    assert submits.keys()==direct.keys()
    out=[]
    for rep in range(1,4):
        for key,c in trace.trace_rows(base/f'r{rep}'/'admit-client.tsv',trace.CLIENT):
            host,s=direct.pop(key)
            assert host==LEADER and s['rc']==0 and c['nid']==1
            r=submits.pop(key)
            k=r['group'],r['term'],r['idx']
            log=logs.pop(k)
            v=partition(r,log,app[LEADER][k])
            assert v['submit']==s['submit_ns']
            for h in PEERS:
                a=app[h][k]
                assert a['n']==r['n']
                v[h+'_apply']=span(a,'entry_ns','exit_ns')
            assert set(v)==set(DURATIONS),set(v)^set(DURATIONS)
            v.update({k:r[k] for k in ('n','group','shards','ri_sleeps','ri_apply_sleeps','spins')})
            v.update(rep=rep, nested=int(not r['sync0']), synced_before_ack=int(log['sync1']<=log['ack']))
            out.append(v)
    assert not (logs or submits or direct)
    return out

def totals(rows, tag, rep, weights, ctx):
    assert rows
    def count(k):return sum(r[k] for r in rows)
    tickets=count('n')
    shards=count('shards')
    d=dict(transport=tag.split('-')[1],rep=rep,weights=weights,calls=len(rows),tickets=tickets,
           distinct_shard_checks=shards,reads_per_rpc=round(shards/len(rows),6),
           reads_per_ticket=round(shards/tickets,6),ri_sleeps=count('ri_sleeps'),
           ri_apply_sleeps=count('ri_apply_sleeps'),avg_read_us=round(count('ri')/shards/1000,6),
           nested_calls=count('nested'),synced_before_ack_calls=count('synced_before_ack'),spins=count('spins'))
    weight=[r['n'] if weights=='ticket' else 1 for r in rows]
    denom=1000*sum(weight)
    weighted_checks=sum(w*r['shards'] for r,w in zip(rows,weight))
    d['weighted_checks_per_rpc']=round(weighted_checks/sum(weight),6)
    d['weighted_read_us']=round(sum(w*r['ri'] for r,w in zip(rows,weight))/weighted_checks/1000,6)
    for field in DURATIONS:
        d[field+'_us']=round(sum(w*r[field] for r,w in zip(rows,weight))/denom,6)
    for field in ['submit','session','ri','propose_to_append','to_send','send_to_ack','apply','proof','fdatasync']:
        ordered=sorted((r[field],w) for r,w in zip(rows,weight))
        for q in (50,95,99):
            goal=(sum(weight)*q+99)//100
            for ns,w in ordered:
                goal-=w
                if goal<=0:
                    d[f'{field}_p{q}_us']=ns/1000
                    break
    return {**d,**ctx}


def recheck(folder, dest):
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
        selected=[t for t in trials if t['case']==tag]
        ctx={k:selected[0][k] for k in ('source','leader','members','shared','other_work')}
        for rep in (1,2,3,'all'):
            trial=[r for r in records if rep=='all' or r['rep']==rep]
            for weight in ('ticket','call'):
                d=totals(trial,tag,rep,weight,ctx)
                if rep!='all':
                    ref,=[r for r in selected if int(r['rep'])==rep]
                    assert int(ref['tickets'])==d['tickets']==65536
                    assert int(ref['calls'])==d['calls']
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
                    **{k:d[k] for k in ['transport','calls','tickets','distinct_shard_checks','reads_per_rpc','avg_read_us',
                      'submit_us','session_us','ri_us','propose_to_append_us','to_send_us','send_to_ack_us',
                      'commit_to_apply_us','apply_us','after_apply_us','proof_us','submit_p95_us']},**ctx))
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
    folder=Path(sys.argv[1]) if len(sys.argv)>1 else Path('rounds/inside')
    dest=Path(sys.argv[2]) if len(sys.argv)>2 else Path('tables')
    recheck(folder,dest)
