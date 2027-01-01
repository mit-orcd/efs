"""Aggregate per-ticket intervals after strict checks. Report means weighted by ticket count and each phase's throughput by trial."""
from pathlib import Path
import json, csv, re, hashlib, statistics, sys, math
from statistics import median

def readcsv(p):
    with p.open(newline='') as f:return list(csv.DictReader(f))
def write(p,items):
    keys=list(dict.fromkeys(k for row in items for k in row))
    if not items:return
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=keys,lineterminator='\n')
        w.writeheader()
        w.writerows(items)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def aggregate(folder):
    sd=folder/'summary'
    opts=json.loads((folder/'options.json').read_text())
    log=folder/'evidence'
    h=json.loads((folder/'run-holds.json').read_text())
    assert {r['host'] for r in h if r['purpose'].startswith('IOR easy 128 KiB TCP over IB')}=={'fcstor003','fcstor005','fcstor007','fcstor008'}
    shared=','.join(sorted({r['host'] for r in h if r['activity']=='cluster'})) or 'none'
    other=' | '.join(r['host']+' '+r['purpose'] for r in h if not r['purpose'].startswith('IOR easy 128 KiB TCP over IB')) or 'none'
    buildlog=(log/'build.log').read_text()
    src=re.search(r'^Source ([a-f0-9]{40})',buildlog,re.M)[1]
    assert (log/'build.exit').read_text().strip()=='0'
    assert 'NOTRUN' not in buildlog
    assert (log/'member-checks.txt').read_text().count('shutdown: outcome=orderly rc=0')==6
    for name in ('driver','server','settings','config'):
        assert sha(log/(name+'.py'))==sha(folder/(name+'.py'))
    ids={n:d for d,n in (line.split() for line in (log/'binary.sha256').read_text().splitlines())}
    ident=dict(arm=folder.name,source=src,settings=json.dumps(opts['settings'],sort_keys=True),order=' then '.join(opts['legs']),run=opts['name'],build=opts['build'],efsd=ids['efsd'],fuse=ids['efs-fuse'],mgmt=ids['efs-mgmt'],bench=ids['efs-bench'],phase=ids['read-phase'],driver=sha(log/'driver.py'),server=sha(log/'server.py'),probe=sha(log/'probe.py'),instrument=sha(log/'instrument.py'),events=sha(log/'fcstor003/events.jsonl'))
    cluster=dict(shared=shared,other_work=other,leader='fcstor007',members='fcstor007 fcstor008 fcstor005')
    ident.update(cluster)
    sets={k:readcsv(sd/(k+'.csv')) for k in ['writes','admission','trace','trace_sizes','trace_other','members','groups','tails']}
    if opts['mixed']:sets['mixed']=readcsv(sd/'mixed.csv')
    out=[]
    for idx,tag in enumerate(opts['legs']):
        def get(k):return [r for r in sets.get(k,[]) if r['case']==tag]
        tr=tag.split('-')[1]
        trial=[]
        for rep in ['1','2','3']:
            r={'arm':folder.name,'source':src[:12],'case':tag,'rep':rep}
            for f in ('writes','admission','trace'):
                x,=[t for t in get(f) if t['rep']==rep]
                if f=='writes':x['put_attempts']=x.pop('attempts')
                if f=='admission':x['rpc_attempts']=x.pop('attempts')
                assert not any(r[k]!=x[k] for k in set(r)&set(x))
                r.update(x)
            r['member_writers']=r.pop('writers')
            assert r['body_count']==r['attempted_tickets']==r['tickets'] and int(r['KiB'])==128 and int(r['t1_left'])==0 and int(r['t1_high'])<=128
            assert int(r['calls'])==int(r['batches'])+int(r['singles'])
            assert abs(float(r['rpc_us'])-float(r['rpc_ms'])*1000)<0.001
            assert abs(float(r['rpc_us'])-sum(float(r[k+'_us']) for k in ('client','transport','server')))<0.000003
            logfile=log/'fcstor003'/tag/('r'+rep)/'write.mount.log'
            mode=opts['settings'].get('EFS_T1_SENDER')
            if mode:assert ('ADMIT_POLICY '+mode+' ') in logfile.read_text(errors='replace')
            else:assert 'ADMIT_POLICY' not in logfile.read_text(errors='replace')
            # Hold the observed batch size distribution and handler durations fixed.
            # The model excludes singleton requests and all non-handler costs.
            bins=[b for b in get('trace_sizes') if b['rep']==rep and b['lo']!='1']
            ns=sum(int(b['server_ns']) for b in bins)
            batches=sum(int(b['calls']) for b in bins)
            tickets=sum(int(b['tickets']) for b in bins)
            assert batches==int(r['batches']) and tickets==int(r['batch_tickets'])
            lanes=2 if mode=='one' else 4
            r.update(model_senders=lanes,batch_server_ms=round(ns/batches/1e6,6),
                     model_GBs=round(lanes*131072*tickets/ns,6),
                     target_batch_ms=round(lanes*131072*tickets/batches/2e6,6))
            r['server_outer_us']=round(float(r['server_us'])-float(r['submit_us']),6)
            r['server_pct']=round(float(r['server_us'])/float(r['rpc_us'])*100,5)
            r.update(cluster)
            trial.append(r)
        assert len(get('trace'))==len(trial)==opts['reps']==3
        assert len(get('mixed'))==opts['mixed']
        for mixed in get('mixed'):
            subset=[x for x in get('trace_other') if x['directory']=='mixed-'+mixed['rep']]
            assert subset and all(x['kind']=='mixed-run' and x['member']=='0' and
                                  x['failures']=='0' for x in subset)
            assert sum(int(x['tickets']) for x in subset)==int(mixed['body_count'])
            assert mixed['verified_files']=='12' and mixed['writer_fsync_n']=='96'
            assert mixed['invalid_rows']==mixed['phase_flags']==mixed['skipped_rows']==mixed['t1_left']=='0'
        assert all(x['kind'] in ('none','mixed-run') for x in get('trace_other'))
        all_puts=sum(int(x['body_count']) for x in trial+get('mixed'))
        assert all(int(x['count'])==all_puts and int(x['fragment_bytes'])==65536*all_puts
                   for x in get('members'))
        assert all(x['one_put_per_chunk']=='PASS' for x in trial)
        if 'r14-' in opts['build'] or 'r15-' in opts['build']:
            if tr=='tcp':
                assert all(x['tcp_info_samples']==x['calls'] for x in get('tails'))
        a=dict(arm=folder.name,source=src[:12],transport=tr,order=idx+1,settings=ident['settings'],wall_trials=' '.join(str(r['wall_MiBs']) for r in trial))
        for key in 'model_senders batch_server_ms model_GBs target_batch_ms wall_MiBs ior_MiBs decimal_GBs mount_cpu_s_per_GiB mean_frag_ms mean_bodies_in_flight queue_ms dispatch_ms return_ms admit_ms active_senders tickets_per_batch t1_fallback t1_parked write_detach_ms'.split():
            a[key]=median(float(r[key]) for r in trial)
        a['calls']=sum(int(r['calls']) for r in trial)
        a['tickets']=sum(int(r['tickets']) for r in trial)
        a['extra_puts']=sum(int(r['extra_puts']) for r in trial)
        for k in 'client transport server submit server_outer rpc conn send recv await reply_send'.split():
            key=k+'_us'
            a[key]=round(sum(float(r[key])*int(r['tickets']) for r in trial)/a['tickets'],6)
        a['server_pct']=round(100*a['server_us']/a['rpc_us'],4)
        for k in 'client transport server submit rpc'.split():
            key='call_'+k+'_us'
            a[key]=round(sum(float(r[key])*int(r['calls']) for r in trial)/a['calls'],6)
        for k in ['transport_p95_us','server_p95_us','submit_p95_us']:
            a['median_'+k]=median(float(r[k]) for r in trial)
        a['mixed_reps']=len(get('mixed'))
        if a['mixed_reps']:
            for k in 'write_MiBs read_MiBs copy_MiBs writer_fsync_p95_ms writer_fsync_max_ms'.split():
                a['mixed_'+k]=round((max if 'max' in k else median)(float(r[k]) for r in get('mixed')),4)
        a.update(cluster)
        out.append(a)
        sets.setdefault('trials',[]).extend(trial)
    for values in sets.values():
        for r in values:r.update(cluster)
    return dict(overview=out,builds=[ident],**sets)

def generate(rounds,dest):
    dest.mkdir(exist_ok=True,parents=True)
    allrows={}
    for folder in rounds:
        for k,rows in aggregate(folder).items():allrows.setdefault(k,[]).extend(rows)
    for key,records in allrows.items():write(dest/(key+'.csv'),records)
    print('Round transport MiB/s, calls, client/transport/server/submit/RPC us, server %, batch, busy, CPU s/GiB')
    for row in allrows['overview']:
        print(' '.join(str(round(row[k],3)) if isinstance(row[k],float) else str(row[k]) for k in 'arm transport wall_MiBs calls client_us transport_us server_us submit_us rpc_us server_pct tickets_per_batch active_senders mount_cpu_s_per_GiB'.split()))
    return allrows
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Enable assertions')
    generate([Path('rounds')/r for r in sys.argv[1:]],Path('tables'))
