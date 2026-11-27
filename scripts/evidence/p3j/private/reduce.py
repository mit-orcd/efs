#!/usr/bin/env python3
"""Fail-closed local leader observation reducer; never a performance verdict."""
import argparse
import collections
import importlib.util
import json
import re
from pathlib import Path

spec=importlib.util.spec_from_file_location('p3j_windows',Path(__file__).parents[1]/'p3j_windows.py')
model=importlib.util.module_from_spec(spec);spec.loader.exec_module(model)
LIMIT=8*1024*1024

def require(ok, message):
    if not ok: raise ValueError(message)

def reduce(raw):
    require(len(raw)<=LIMIT,'capture exceeds bound')
    rows=[json.loads(line) for line in raw.splitlines()]
    require(len(rows)>=2 and rows[0].get('kind')=='start' and rows[0].get('version')==1,'missing start/version')
    token=rows[0].get('source_token')
    require(isinstance(token,str) and (token=='local-control' or re.fullmatch(r'[0-9a-f]{64}',token)), 'missing/invalid source token')
    require(rows[-1].get('kind')=='end','missing terminal')
    end=rows[-1];events=rows[1:-1]
    require(end['events']==len(events)<=rows[0]['capacity']<=8192 and end['dropped']==0 and end['active']==0,'loss/overflow/active capture')
    arrivals={};tickets=collections.defaultdict(list);outcomes={};proposals={};results={};commits={}
    windows={};membership={};ready=set();opened=None;last_ns=0;waits=[];views={};cores={};closed=set()
    for seq,row in enumerate(events,1):
        require(type(row.get('seq')) is int and row['seq']==seq,'lost/reordered/duplicate record')
        require(type(row.get('ns')) is int and row['ns']>=last_ns,'nonmonotonic time')
        last_ns=row['ns'];k=row['kind']
        require(opened is None or k in ('member','window_close'),'interleaved window')
        if k=='arrival':
            i=row['id'];require(i>0 and i not in arrivals and i not in proposals,'duplicate arrival')
            require(row['tag'] in (39,90) and 0<=row['tickets']<=32,'bad admission kind/count')
            arrivals[i]=row
        elif k=='ticket':
            i=row['arrival'];require(i in arrivals and i not in outcomes and i not in ready,'ticket outside arrival')
            require(row['ordinal']==len(tickets[i])<arrivals[i]['tickets'],'ticket order/count')
            require(row['epoch']>0 and row['ticket_seq']>0 and row['bytes']>0,'bad ticket')
            tickets[i].append(row)
        elif k=='ready':
            i=row['arrival'];require(i in arrivals and i not in outcomes,'ready outside request')
            require(len(tickets[i])==arrivals[i]['tickets'],'incomplete ticket set')
            ready.add(i)
        elif k=='window_open':
            w=row['window'];require(opened is None and w not in windows,'duplicate window')
            windows[w]=[row,[]];opened=w
        elif k=='member':
            i=row['arrival'];require(opened==row['window'] and i in ready and i not in outcomes and i not in membership,'invalid cohort membership')
            a=arrivals[i];v=windows[opened][0]
            require(a['tag']==39 and a['tickets']==1 and a['leader']>=0 and all(a[x]==v[x] for x in ('group','leader','term')),'cross leader/term cohort')
            membership[i]=opened;windows[opened][1].append(i)
        elif k=='window_close':
            require(opened==row['window'],'window lifecycle mismatch');opened=None
        elif k=='proposal':
            i=row['id'];a=row['arrival'];require(i>0 and i not in proposals and i not in arrivals,'duplicate proposal')
            require(not a or a in arrivals and a not in outcomes,'proposal outside request')
            require(row['term']>0 and row['leader']>=0,'nonleader proposal')
            proposals[i]=row
        elif k=='proposal_result':
            i=row['id'];require(i in proposals and i not in results,'unmatched proposal result')
            require((row['rc']==0 and row['index']>0) or (row['rc']!=0 and row['index']==0),'invalid proposal index')
            results[i]=row
        elif k in ('core_open','core_close'):
            g=row['group'];identity=(row['node'],row['boot'])
            if k=='core_open':
                require(g not in cores,'reopened core: separate capture required')
                cores[g]=row
            else:
                require(g in cores and g not in closed and identity==(cores[g]['node'],cores[g]['boot']),'unmatched core close')
                base=cores[g]['applied'];require(row['commit']>=base and row['applied']==row['commit'],'undrained committed tail')
                observed={i for group,i in commits if group==g and i>base}
                require(len(observed)==row['commit']-base and all(base<i<=row['commit'] for i in observed),'missing committed prefix (restore/snapshot/observation gap)')
                closed.add(g)
        elif k=='commit':
            require(row['group'] in cores and row['group'] not in closed,'commit outside core lifetime')
            require((row['node'],row['boot'])==(cores[row['group']]['node'],cores[row['group']]['boot']),'conflicting core identity')
            key=(row['group'],row['index']);value=(row['term'],row['tag'],row.get('hash'))
            require(row['index']>0 and row['term']>0,'invalid commit identity')
            require(key not in commits or commits[key]==value,'conflicting committed identity')
            commits[key]=value
        elif k=='wait':
            require(row['arrival'] in arrivals and row['arrival'] not in outcomes,'wait outside request')
            require(row['end_us']<=row['cap_us'] and row['state'] in ('start','extend','timeout'),'invalid wait/deadline')
            waits.append(row)
        elif k=='finish_view':
            i=row['arrival'];require(i in arrivals and i not in outcomes and i not in views,'duplicate finish view');views[i]=row
        elif k=='outcome':
            i=row['id'];require(i in arrivals and i not in outcomes,'unmatched request outcome');outcomes[i]=row
        else: raise ValueError('unknown record kind: '+k)
    require(opened is None and set(arrivals)==set(outcomes) and set(proposals)==set(results),'incomplete lifecycle')
    require(set(cores)==closed,'missing final core cursor')
    for i,a in arrivals.items():require(len(tickets[i])==a['tickets'],'lost tickets')
    # Every accepted local proposal is uniquely identified, even if uncommitted.
    accepted={};by_arrival=collections.defaultdict(list)
    for i,p in proposals.items():
        r=results[i]
        if p['arrival'] and p['tag']==arrivals[p['arrival']]['tag']:by_arrival[p['arrival']].append((p,r))
        if r['rc']!=0:continue
        key=(p['group'],r['index'],p['term'])
        require(key not in accepted,'conflicting/duplicate accepted proposal identity')
        accepted[key]=p
        if (p['group'],r['index']) in commits:
            c=commits[p['group'],r['index']]
            # A later leader may replace an uncommitted index; retain separately.
            if c[0]==p['term']:require(c[1]==p['tag'],'proposal/commit conflict')
    admitted={};identities={};retries=0;eligible={};leader_changes=0;unattributed=0
    for i,a in arrivals.items():
        o=outcomes[i]
        local_commit=any(commits.get((p['group'],r['index']),())[:2]==(p['term'],p['tag']) for p,r in by_arrival[i])
        for t in tickets[i]:
            identity=(a['group'],t['session'],t['epoch'],t['ino'],t['inode_gen'],t['ci'],t['ticket_seq'])
            value=(t['object'],t['bytes'],t.get('hash'))
            if identity in identities:
                require(identities[identity]==value,'conflicting retry ticket');retries+=1
            identities[identity]=value
            ok=o['rc']==0 and ((a['tag']==39 and o['salt']==1) or (a['tag']==90 and o['salt'] & (1<<t['ordinal'])))
            # Denominator is observed successful admission bytes, not throughput,
            # unique logical file bytes or inferred commitment of failed calls.
            if ok and a['leader']>=0 and local_commit:admitted[identity]=t['bytes']
            elif ok:unattributed+=1
        ps=by_arrival[i]
        changed=any((p['leader'],p['term'])!=(a['leader'],a['term']) for p,_ in ps)
        if i in views:changed |= (views[i]['leader'],views[i]['term'])!=(a['leader'],a['term'])
        leader_changes+=bool(changed)
        if i in membership and a['tag']==39 and len(ps)==1 and not changed:
            p,r=ps[0];c=commits.get((p['group'],r['index']))
            if c and c[:2]==(p['term'],39) and o['rc']==0 and o['salt']==1:
                t=tickets[i][0]
                eligible[i]=dict(group=a['group'],session=t['session'],epoch=t['epoch'],seq=t['ticket_seq'])
    nbytes=sum(admitted.values())
    j_input=dict(mib=nbytes/1048576,windows=[[eligible[i] for i in ids if i in eligible] for _,ids in windows.values()])
    hist=collections.Counter(c[1] for c in commits.values())
    return dict(verdict='PASS',source_token=rows[0].get('source_token'),meaning='bounded instrumentation accounting; no performance acceptance',
        requests=len(arrivals),retries=retries,leader_changed_requests=leader_changes,
        proposals=len(proposals),accepted_proposals=len(accepted),committed_entries=len(commits),
        commit_callbacks=sum(r['kind']=='commit' for r in events),entry_tags=dict(sorted(hist.items())),
        refused_requests=sum(o['rc']!=0 for o in outcomes.values()),
        wait_timeouts=sum(w['state']=='timeout' for w in waits),
        admitted_bytes=nbytes,successful_tickets_without_local_commit=unattributed,
        denominator='deduplicated admitted logical object bytes (2 * fragment_len), locally proposed and observed committed; not user write bytes',
        all_entries_per_admitted_mib=len(commits)/j_input['mib'] if nbytes else None,
        p3j_input=j_input,p3j_model=model.summarize(j_input) if nbytes else None,
        gates={k:'NOTRUN' for k in ('P1_frozen','private_AB','affected_Stage2','performance_acceptance')})

def main():
    ap=argparse.ArgumentParser();ap.add_argument('capture',type=Path);ap.add_argument('--manifest',type=Path);args=ap.parse_args()
    with args.capture.open('rb') as f:raw=f.read(LIMIT+1)
    result=reduce(raw)
    if result['source_token']!='local-control':
        require(args.manifest is not None,'live capture requires source manifest')
        manifest=json.loads(args.manifest.read_text())
        require(result['source_token']==manifest['source_token'],'capture/source identity mismatch')
    print(json.dumps(result,sort_keys=True,indent=2))
if __name__=='__main__':main()
