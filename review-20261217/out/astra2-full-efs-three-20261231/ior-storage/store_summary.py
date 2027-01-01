"""Validate and summarize store_probe.py output (Python 3.9+, no packages).

Usage:
  python3 -B store_summary.py --easy path/to/round/evidence
  python3 -B store_summary.py --easy --tsv path/to/round/evidence > summary.tsv
  python3 -B store_summary.py path/to/single/member/leg

Averages and quantiles in microseconds per PUT unless noted. Columns
open_call_us and write_call_us use actual call counts. Async barriers are
one per sync epoch, not costs that can be added to per-fragment service.
Overlap uses intersection of write and barrier spans on the same root.
"""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
import re
import sys


def require(condition, *args):
    if not condition:
        raise ValueError(' '.join(map(str, args)))


def read(path):
    with path.open() as f:
        for i, row in enumerate(csv.DictReader(f, delimiter='\t'), 2):
            require(row and None not in row and None not in row.values(), path, 'bad row', i)
            yield {k: v if k == 'uuid' else int(v) for k, v in row.items()}


def key(p):
    return p['uuid'], p['epoch']


def sessions(directory):
    answer = {}
    for mount in directory.glob('*/*.mount.log'):
        ids = re.findall(r'session uuid=([0-9a-f]{32}) epoch=(\d+)',mount.read_text(errors='replace'))
        if not ids:
            continue
        require(len(ids)==1,mount,'ambiguous mount')
        uid, epoch = ids[0]
        sid = uid, int(epoch)
        require(sid not in answer, mount,'duplicate session',sid)
        answer[sid] = (mount.parent.name, mount.name.split('.')[0])
    return answer


def logged(evidence, member, leg):
    file = evidence/'member-checks.txt'
    if not file.exists():
        return
    path = str(Path(member)/leg/'member.log')
    payload = {}
    for line in file.read_text(errors='replace').splitlines():
        if line.startswith('@ '):
            current = line[2:]
            payload[current] = []
        elif 'PUT_NS status queue floors held store bytes errors count ' in line:
            payload[current].append(tuple(map(int,line.split('errors count ',1)[1].split())))
    require(len(payload.get(path,()))==1, file,'missing PUT_NS', path)
    return payload[path][0]


def add(rows, name):
    return sum(r[name] for r in rows)


def validate_cost(r, label):
    def budget(a,*names):
        require(r[a+'_ns']==sum(r[n+'_ns'] for n in names),label,a,'bad split')
    budget('store','setup','queue','service','return')
    budget('queue','slot','wake')
    budget('service','open','write','finish','sync','other')
    budget('sync','file_sync','dir_sync','note')
    require(r['puts']>0 and r['writes']>=r['puts'] and r['opens']>=r['puts'],label,'count')
    require(not (r['errors'] or r['invalid'] or r['unmatched']),label,'invalid/dropped PUTs')
    require(r['throttle_ns']<=r['note_ns'],label,'throttle exceeds note')
    require(r['start_ns']<=r['end_ns'],label,'time')
    require(r['async']<=r['puts'] and r['writevs']<=r['writes'],label,'nested counts')
    require(r['overlap_n']<=r['puts'] and r['overlap_write_ns']<=r['write_ns'],label,'overlap')
    require(r['fallback']<=r['puts'] and r['fallback_queue_ns']<=r['queue_ns'],label,'fallback')
    if r['inline']==r['puts']:
        require(r['queue_ns']==0,label,'inline queue')


def load(member_dir, easy=False):
    leg, host, base = member_dir.name, member_dir.parent.name, member_dir.parent.parent
    def values(name):
        return list(read(member_dir/('store-'+name+'.tsv')))
    counts, = values('counts')
    totals, windows, bars = map(values, ('puts','windows','barriers'))
    require(not any(counts[k] for k in ('dropped','dropped_barriers','io_error')),member_dir,counts)
    require(counts['puts']==add(totals,'puts') and counts['barriers']==len(bars)
            and counts['sessions']==len(totals),member_dir,'file counts')
    keys = set(map(key,totals))
    require(len(keys)==len(totals) and keys==set(map(key,windows)),member_dir,'session sets')
    labels = sessions(base/'fcstor003'/leg)
    if labels:
        require(keys<=labels.keys(), member_dir,'unknown sessions',keys-labels.keys())
    previous = logged(base, host, leg)
    if previous:
        auth, queue, floors, _, store, size, errors, n = previous
        fields = ('authority_ns','fence_ns','store_ns','bytes','errors','puts')
        require((auth,queue+floors,store,size,errors,n)==tuple(add(totals,k) for k in fields),
                member_dir,'does not agree with PUT_NS')
    if easy:
        require(previous and labels,member_dir,'missing log/labels')
        require(keys=={k for k,v in labels.items() if v[1]=='write'},member_dir,'missing write sessions')
    by_window,by_seq=defaultdict(list),defaultdict(list)
    for w in windows:
        validate_cost(w,member_dir)
        by_window[key(w)].append(w)
    identities = set()
    for b in bars:
        require(not b['rc'] and not b['shared'],member_dir,'failed/shared barrier',b)
        require(b['start_ns']+b['syncfs_ns']+b['pwrite_ns']+b['fdatasync_ns']<=b['end_ns'],
                member_dir,'nested barrier times',b)
        require(b['frags']>=b['matched'] and b['bytes']>=b['matched_bytes'],member_dir,'barrier size',b)
        packet = b['root'],b['seq']
        require(packet not in identities,member_dir,'duplicate barrier',packet)
        identities.add(packet)
        if b['matched']:
            require(key(b) in keys,member_dir,'unknown durable sequence',b)
            by_seq[key(b)].append(b)
    for r in sorted(totals,key=lambda x:x['start_ns']):
        sid=key(r)
        win=by_window[sid]
        seq=by_seq[sid]
        validate_cost(r,member_dir)
        require(len(win)==len({w['start_ns']//100000000 for w in win}),member_dir,'duplicate window')
        require(min(w['start_ns'] for w in win)==r['start_ns']
                and max(w['end_ns'] for w in win)==r['end_ns'],member_dir,'window edges')
        for name in win[0]:
            if name in ('uuid','epoch','start_ns','end_ns'):
                continue
            require(add(win,name)==r[name],member_dir,name,'window sum')
        require(add(seq,'matched')==r['async'],member_dir,'async fragments')
        if r['async']==r['puts']:
            require(add(seq,'matched_bytes')==r['physical'],member_dir,'async bytes')
        if easy:
            # Dirty eviction can issue extra PUT bodies. Match actual attempts
            # to the per-mount client counters, retaining the 8 GiB lower bound.
            import json
            rep, kind=labels[sid]
            metrics=json.loads((base/'fcstor003'/leg/rep/'phase.json').read_text())['metrics']
            require(r['puts']==metrics[0][0]==metrics[0][5],member_dir,'client PUT count mismatch',sid)
            require(r['puts']>=65536 and r['bytes']==r['puts']*65536
                    and r['physical']==r['puts']*(65536+4096),member_dir,'unexpected IOR geometry',sid)
        rep,kind=labels.get(sid,(str(sid[1]),'unknown'))
        row = dict(host=host,leg=leg,rep=rep,kind=kind)
        row.update(r)
        row.update(derive(r,seq))
        yield row


def derive(r,bars):
    out={}
    n=r['puts']
    for k,v in r.items():
        if k.endswith('_p50_ns'):
            prefix=k[:-7]
            quant=[r[prefix+'_'+q+'_ns'] for q in ('p50','p95','p99','max')]
            require(quant==sorted(quant) and quant[-1]<=r[prefix+'_ns'],key(r),prefix,'quantiles')
            out[prefix+'_us']=r[prefix+'_ns']/n/1000
            for q,x in zip(('p50','p95','p99','max'),quant):
                out[prefix+'_'+q+'_us']=x/1000
    for name in ('open','write'):
        out[name+'_call_us']=r[name+'_ns']/1000/r[name+'s']
        out[name+'_cpu_pct']=100*r[name+'_cpu_ns']/r[name+'_ns'] if r[name+'_ns'] else None
    overlap=r['overlap_n']
    out['overlap_pct']=100*overlap/n
    out['overlap_us']=r['overlap_write_ns']/overlap/1000 if overlap else None
    out['no_overlap_us']=(r['write_ns']-r['overlap_write_ns'])/(n-overlap)/1000 if n>overlap else None
    out['fallback_pct']=100*r['fallback']/n
    out['fallback_us']=r['fallback_queue_ns']/1000/r['fallback'] if r['fallback'] else None
    out['barriers']=len(bars)
    out['extra_barrier_frags']=add(bars,'frags')-add(bars,'matched')
    durations=sorted(b['end_ns']-b['start_ns'] for b in bars)
    out['barrier_us']=sum(durations)/len(bars)/1000 if bars else None
    out['barrier_p95_us']=durations[(len(bars)*95-1)//100]/1000 if bars else None
    out['barrier_amortized_us']=sum(durations)/n/1000
    for metric in ('syncfs','pwrite','fdatasync'):
        out[metric+'_us']=add(bars,metric+'_ns')/len(bars)/1000 if bars else None
    return out


def cli():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path,nargs='+')
    parser.add_argument('--easy',action='store_true',help='Require complete 128 KiB IOR easy 8 GiB writes, mount UUIDs and PUT_NS')
    parser.add_argument('--tsv',action='store_true',help='Show all counters, quantiles and derived fields')
    args=parser.parse_args()
    rows=[]
    for path in args.source:
        path=path.resolve()
        if (path/'evidence').is_dir():
            path=path/'evidence'
        markers=sorted(path.rglob('store-counts.tsv'))
        require(markers,path,'no storage traces')
        if args.easy and (path/'member-checks.txt').exists():
            members={m.parent.relative_to(path) for m in markers}
            checks={Path(l[2:]).parent for l in (path/'member-checks.txt').read_text(errors='replace').splitlines() if l.startswith('@ ')}
            require(members==checks,path,'storage coverage',members^checks)
        for m in markers:
            for r in load(m.parent,args.easy):
                rows.append(dict(source=path,**r))
    require(rows,'no PUTs')
    short='leg host rep puts store_us queue_us slot_us wake_us open_us open_cpu_pct write_us write_cpu_pct sync_us throttle_us other_us return_us store_p95_us barriers syncfs_us fdatasync_us overlap_pct overlap_us no_overlap_us'.split()
    names=list(rows[0]) if args.tsv else short
    writer=csv.writer(sys.stdout,delimiter='\t',lineterminator='\n')
    writer.writerow(names)
    for row in rows:
        def fmt(v):
            if isinstance(v,float):
                return round(v,6 if args.tsv else 2)
            return '-' if v is None else v
        writer.writerow([fmt(row[k]) for k in names])


if __name__=='__main__':
    cli()
