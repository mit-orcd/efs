#!/usr/bin/env python3
"""Strict distributed file/entry graph from the private H observer; no time-window attribution."""
import argparse
from collections import defaultdict, deque
import hashlib
import importlib.util
import json
from pathlib import Path

_spec=importlib.util.spec_from_file_location('gh_reduce',Path(__file__).with_name('reduce.py'))
base=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(base)
LIMIT=32*1024*1024
MAX_EVENTS=32768
MAX_INPUT_BYTES=16*1024*1024
ZERO='0'*64
PHASE={1:'create',2:'write',3:'fsync',4:'close',5:'admit',6:'put',7:'publish',8:'settle',9:'job',10:'enqueue',11:'status',12:'background_publish',50:'server'}


def parse(raw, session, source):
    if len(raw)>LIMIT or not raw.endswith(b'\n'): raise ValueError('oversize/truncated H capture')
    rows=[json.loads(line,object_pairs_hook=base.unique) for line in raw.splitlines()]
    if len(rows)<2: raise ValueError('H boundaries missing')
    start,end=rows[0],rows[-1]
    base.exact(start,'kind schema session source host pid capacity')
    base.exact(end,'kind events lost incomplete')
    if start['kind']!='start' or start['schema']!=2 or type(start['schema']) is not int or end['kind']!='end': raise ValueError('H schema')
    if start['session']!=session or start['source']!=source: raise ValueError('H source/session')
    import re
    if not re.fullmatch('[0-9a-f]{64}',source) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',session): raise ValueError('invalid identity')
    if not isinstance(start['host'],str) or not re.fullmatch(r'(?:[0-9a-f]{2}){1,255}',start['host']): raise ValueError('host identity')
    base.uint(start['pid'],1);base.uint(start['capacity'],1,65536)
    if base.uint(end['events'],0,start['capacity'])!=len(rows)-2 or base.uint(end['lost']) or base.uint(end['incomplete']): raise ValueError('H loss/overflow/incomplete')
    clock={};events={}
    for i,r in enumerate(rows[1:-1],1):
        base.exact(r,'seq kind thread ns ref x hash')
        for k in ('seq','kind','thread','ns','ref'):base.uint(r[k])
        if r['seq']!=i or not r['thread'] or not r['ns'] or r['ns']<clock.get(r['thread'],0): raise ValueError('H ordering/clock')
        clock[r['thread']]=r['ns']
        if not isinstance(r['x'],list) or len(r['x'])!=6:raise ValueError('H payload')
        for x in r['x']:base.uint(x)
        if not isinstance(r['hash'],str) or not re.fullmatch('[0-9a-f]{64}',r['hash']):raise ValueError('H digest')
        if r['kind'] not in range(1,13):raise ValueError('unknown/unsupported H event')
        if r['kind'] not in (1,3,6) and r['hash']!=ZERO:raise ValueError('unexpected digest')
        events[i]=r
    return (start['host'],start['pid']),events


def summarize(captures,session,source,participants,expected_files):
    """participants is the externally admitted complete process roster, not inferred."""
    if not 1<=len(captures)<=64:raise ValueError('H process bound')
    if sum(len(raw) for raw in captures)>MAX_INPUT_BYTES:raise ValueError('H aggregate input bound')
    streams=dict()
    for raw in captures:
        p,events=parse(raw,session,source)
        if p in streams:raise ValueError('duplicate process lifetime')
        streams[p]=events
    if sum(len(e) for e in streams.values())>MAX_EVENTS:raise ValueError('H analysis event bound')
    if not 1<=len(expected_files)<=128:raise ValueError('H workload file bound')
    expected={tuple(f) for f in expected_files}
    if len(expected)!=len(expected_files) or any(len(f)!=3 or any(type(n) is not int or n<0 for n in f) or not f[1] or not f[2] for f in expected):raise ValueError('expected FileID roster')
    roster=[tuple(p) for p in participants]
    if len(set(roster))!=len(roster) or set(roster)!=set(streams):raise ValueError('incomplete/duplicate admitted roster')
    scopes={};ends={};bindings={};sends={};sent={};waits={};waitends={};proposals=[];commits={};outcomes=[];dependencies=[];index_only=[]
    parent={};receives=defaultdict(list);transmits=defaultdict(list);children=defaultdict(list)
    for proc,events in streams.items():
        stack=defaultdict(list)
        for seq,r in events.items():
            key=proc+(seq,);ref=proc+(r['ref'],) if r['ref'] else None
            k=r['kind'];x=r['x'];tid=r['thread']
            if k in (3,4,6,8,12) and ref is not None and (not stack[tid] or stack[tid][-1]!=ref):raise ValueError('event outside active thread scope')
            if k==1:
                if x[0] not in PHASE or x[5]:raise ValueError('scope kind/payload')
                if x[0]!=50 and (any(x[2:]) or r['hash']!=ZERO):raise ValueError('scope payload')
                if x[0]==50:
                    if ref or x[1] or not x[4] or r['hash']==ZERO:raise ValueError('server request identity')
                    receives[r['hash']].append(key)
                elif ref is not None:
                    if ref not in scopes:raise ValueError('orphan/forward scope parent')
                    if x[0]!=9 and (not stack[tid] or stack[tid][-1]!=ref):raise ValueError('wrong thread parent')
                elif stack[tid]:raise ValueError('lost thread context')
                stack[tid].append(key);scopes[key]=r;parent[key]=ref
            elif k==2:
                if ref not in scopes or ref in ends or not stack[tid] or stack[tid][-1]!=ref or any(x[1:]):raise ValueError('scope terminal mismatch')
                stack[tid].pop();ends[ref]=r
            elif k==3:
                if ref not in scopes or not x[1] or x[5] or r['hash'][32:]!='0'*32:raise ValueError('file binding')
                if x[3] and (not x[4] or r['hash']==ZERO):raise ValueError('partial ticket identity')
                if not x[3] and r['hash']!=ZERO:raise ValueError('UUID without epoch')
                bindings[key]=(ref,tuple(x[:3]),(r['hash'][:32] if x[3] else None,x[3],x[4]) if x[4] else None)
            elif k==12:
                if x[0]>255 or not x[1] or x[2] or x[3]>255 or x[4] or x[5]:raise ValueError('index-only completion payload')
                if ref is not None and ref not in scopes:raise ValueError('index-only context')
                index_only.append((key,ref,x))
            elif k in (4,5):
                if x[0]>255 or x[3]>255 or x[5]:raise ValueError('entry payload')
                if k==4:
                    if ref is not None and ref not in scopes:raise ValueError('proposal context')
                    proposals.append((key,ref,x))
                else:
                    if not x[1] or not x[2] or x[4]:raise ValueError('committed identity')
                    index=tuple(x[:2]);value=tuple(x[2:4])
                    if index in commits and commits[index]!=value:raise ValueError('conflicting committed entry')
                    commits[index]=value
            elif k==6:
                if ref is not None and ref not in scopes:raise ValueError('send context')
                if x[0]>255 or x[1]>1048576 or not x[2] or any(x[3:]) or r['hash']==ZERO:raise ValueError('wire payload')
                sends[key]=(ref,r);transmits[r['hash']].append(key)
            elif k==7:
                if ref not in sends or ref in sent or any(x[1:]):raise ValueError('send result')
                sent[ref]=r
            elif k==8:
                if ref is not None and ref not in scopes:raise ValueError('wait context')
                if x[0] not in (1,2,3) or any(x[2:]):raise ValueError('wait kind')
                target=proc+(x[1],) if x[1] else None
                if x[0] in (2,3) and (target not in scopes):raise ValueError('job wait target')
                if x[0]==3 and (scopes[target]['x'][0]!=7 or not any(a==target for a,b in dependencies)):raise ValueError('publication wait without owner')
                waits[key]=(ref,target,r)
            elif k==9:
                if ref not in waits or ref in waitends or any(x[1:]) or waits[ref][2]['thread']!=tid or r['ns']<waits[ref][2]['ns']:raise ValueError('wait terminal')
                waitends[ref]=r
            elif k==11:
                dest=proc+(x[0],)
                if ref not in scopes or dest not in scopes or any(x[1:]):raise ValueError('unmatched job dependency')
                if scopes[ref]['x'][0] not in (5,7,10) or scopes[dest]['x'][0] not in (5,7,9,12):raise ValueError('invalid job dependency kind')
                dependencies.append((ref,dest))
            elif k==10:
                if ref not in bindings or x[0] not in (5,6,7,8) or x[1]>1 or any(x[3:]):raise ValueError('phase outcome')
                outcomes.append((ref,x))
        if any(stack.values()):raise ValueError('open scopes')
    if len(waits)>1024 or len(dependencies)>128:raise ValueError('H analysis wait/dependency bound')
    if set(scopes)!=set(ends) or set(sends)!=set(sent) or set(waits)!=set(waitends):raise ValueError('unfinished evidence')
    # A digest identifies exact bytes + directed endpoints. Repeated equal requests
    # are deliberately ambiguous: never use timestamps or occurrence order to pair.
    # Retry traces still retained, but no per-file claim from an ambiguous join.
    matched={};unlinked_requests=0
    for digest,rs in receives.items():
        ss=transmits.get(digest,[])
        if len(rs)!=1 or len(ss)!=1:
            if not ss or all(sends[s][0] is None for s in ss):
                unlinked_requests+=len(rs);continue
            raise ValueError('ambiguous/unmatched RPC identity')
        send=ss[0]
        if sends[send][1]['x'][:2]!=[scopes[rs[0]]['x'][2],scopes[rs[0]]['x'][3]] or sends[send][1]['x'][2]!=scopes[rs[0]]['x'][4]:raise ValueError('request frame identity conflict')
        if sent[send]['x'][0]:raise ValueError('request observed after failed send')
        recv=rs[0];matched[send]=recv;parent[recv]=sends[send][0]
    for send,(scope,row) in sends.items():
        if scope is not None and send not in matched:raise ValueError('file-scoped request not observed at server')
    consumed=set()
    for wk,(scope,target,row) in waits.items():
        if row['x'][0]==1 and scope is not None:
            if target not in sends or sends[target][0]!=scope or sends[target][1]['thread']!=row['thread'] or sent[target]['x'][0] or target in consumed:
                raise ValueError('unmatched/duplicate scoped reply wait')
            consumed.add(target)
    for s,p in parent.items():
        if p is not None:children[p].append(s)
    def ancestors(node):
        seen=set()
        while node is not None:
            if node in seen or len(seen)>=64:raise ValueError('causal cycle/depth')
            seen.add(node);yield node;node=parent[node]
    ancestry={s:set(ancestors(s)) for s in scopes}
    for s,p in parent.items():
        if p is not None and s[:2]==p[:2] and (scopes[s]['ns']<scopes[p]['ns'] or ends[s]['ns']>ends[p]['ns']):raise ValueError('child outside local owner lifetime')
    edges={s:set(children[s]) for s in scopes}
    for a,b in dependencies:
        if ends[a]['ns']<scopes[b]['ns'] or ends[b]['ns']<scopes[a]['ns']:raise ValueError('nonoverlapping dependency lifetimes')
        edges[a].add(b)
    degree={s:0 for s in scopes}
    for targets in edges.values():
        for b in targets:degree[b]+=1
    ready=deque(s for s,n in degree.items() if n==0);seen=0
    while ready:
        s=ready.popleft();seen+=1
        for b in edges[s]:
            degree[b]-=1
            if not degree[b]:ready.append(b)
    if seen!=len(scopes):raise ValueError('cyclic completion dependencies')
    # Resolve FileID only from explicit generation-bearing bindings. Inode reuse
    # or multiple exports with the same bare inode is refused, not guessed.
    known=defaultdict(set)
    for scope,file,ticket in bindings.values():
        if file[2]:known[file[1]].add(file)
    # REPORT carries FileID + PUT sequence; resolve only against the same
    # client process's exact UUID/epoch ticket bindings, refusing ambiguity.
    for binding,(scope,file,ticket) in list(bindings.items()):
        if ticket and ticket[0] is None:
            candidates={t for b,(s,f,t) in bindings.items() if b[:2]==binding[:2] and f==file and t and t[0] is not None and t[2]==ticket[2] and scopes[s]['x'][0] in (5,6,8,11)}
            if len(candidates)!=1:raise ValueError('ambiguous/unmatched REPORT ticket')
            bindings[binding]=(scope,file,next(iter(candidates)))
    if {f for fs in known.values() for f in fs}!=expected:raise ValueError('missing/unexpected workload FileID')
    explicit=defaultdict(set)
    for scope,file,ticket in bindings.values():
        if file[2]:explicit[scope].add(file)
        else:
            candidates={f for f in known[file[1]] if f[0]==file[0]}
            if len(candidates)!=1:raise ValueError('unresolved FileID generation')
            explicit[scope].update(candidates)
    for s,row in scopes.items():
        ino=row['x'][1]
        if ino:
            if len(known[ino])!=1:raise ValueError('ambiguous or missing inode generation')
            explicit[s].update(known[ino])
    # A successful CREATE result binds its still-active FUSE create ancestor.
    for s,files in list(explicit.items()):
        if scopes[s]['x'][0]==1:
            for a in ancestors(s):
                if scopes[a]['x'][0]==1:explicit[a].update(files)
    assigned={}
    def files_of(s):
        if s is None:return set()
        if s in assigned:return assigned[s]
        f=explicit[s] or files_of(parent[s]);assigned[s]=set(f);return assigned[s]
    for s in scopes:files_of(s)
    perfile={f:dict(entries=set(),blocked=set(),phases=set(),waits=[],tickets=defaultdict(set),failed=0,uncommitted=0,scope_errors=[]) for fs in known.values() for f in fs}
    unbound_file_scopes=0
    for s,row in scopes.items():
        typ=row['x'][0]
        value=ends[s]['x'][0];rc=value if value<(1<<63) else value-(1<<64)
        if typ in (1,2,3,4) and not files_of(s):unbound_file_scopes+=1
        if rc and (typ!=2 or rc<0):
            for f in files_of(s):perfile[f]['scope_errors'].append(dict(phase=PHASE[typ],rc=rc))
        if typ in (1,4) and ends[s]['x'][0]==0:
            for f in files_of(s):perfile[f]['phases'].add(PHASE[typ])
    for binding,x in outcomes:
        scope,file,ticket=bindings[binding]
        for f in explicit[scope]:
            # A batch's individual outcome only applies to this binding's file.
            if f[:2]!=file[:2] or (file[2] and f[2]!=file[2]):continue
            if x[1] and x[2]==0:
                perfile[f]['phases'].add(PHASE[x[0]])
                if ticket:perfile[f]['tickets'][ticket].add(PHASE[x[0]])
            else:perfile[f]['failed']+=1
    linked=defaultdict(set);uncommitted=0
    for key,s,x in proposals:
        if x[4]:continue
        if not x[1] or not x[2]:raise ValueError('accepted proposal missing index/term')
        index=tuple(x[:2])
        if index not in commits:
            uncommitted+=1
            for f in files_of(s):perfile[f]['uncommitted']+=1
            continue
        if commits[index]!=tuple(x[2:4]):raise ValueError('proposal/commit conflict')
        if s is not None:
            for a in ancestors(s):linked[a].add(index)
            for f in files_of(s):perfile[f]['entries'].add(index)
    # A successful index-only completion cannot inherit a term merely because
    # that index appears in the census. Only a causally linked exact proposal
    # in its request subtree may establish that entry for the caller.
    unresolved_index_only=0
    for key,s,x in index_only:
        index=tuple(x[:2])
        if s is None or index not in linked[s] or commits[index][1]!=x[3]:
            unresolved_index_only+=1
            for f in files_of(s):perfile[f]['uncommitted']+=1
    dependency_cache={}
    def depends(root,node):
        if root in dependency_cache:return bool(dependency_cache[root]&ancestry[node])
        reachable={root}
        for _ in range(len(dependencies)+1):
            added={b for a,b in dependencies if bool(reachable&ancestry[a])}-reachable
            if not added:break
            reachable.update(added)
        dependency_cache[root]=reachable
        return bool(reachable&ancestry[node])
    # The bounded workload supports one foreground writer/file. Concurrent
    # background publication/admission/PUT must have an explicit dependency;
    # otherwise refusing is safer than reporting an undercount of writer rounds.
    foreground=[s for s in scopes if scopes[s]['x'][0] in (1,2,3,4)]
    for writer in foreground:
        for other in scopes:
            if writer[:2]!=other[:2] or scopes[writer]['thread']==scopes[other]['thread'] or scopes[other]['x'][0] not in (1,2,3,4,5,6,7):continue
            if not files_of(writer)&files_of(other):continue
            if ends[writer]['ns']<scopes[other]['ns'] or ends[other]['ns']<scopes[writer]['ns']:continue
            if not depends(writer,other) and not any(scopes[a]['x'][0]==12 for a in ancestry[other]):raise ValueError('overlapping file work without writer dependency')
    # Count only explicit reply waits, or jobs the writer actually waited on.
    # For a job, include replies whose local completion is after the writer wait
    # began and before it ended; no cross-machine clock comparison is made.
    for wk,(s,target,row) in waits.items():
        if s is None:continue
        writer=next((a for a in ancestors(s) if scopes[a]['x'][0] in (1,2,3)),None)
        if writer is None or writer[:2]!=s[:2] or scopes[writer]['thread']!=row['thread']:continue
        end=waitends[wk];entries=set()
        if row['x'][0]==1:
            if target not in sends or sends[target][0] is None:raise ValueError('writer reply without send identity')
            if target in matched:entries.update(linked[matched[target]])
        else:
            for rk,(rs,rt,rr) in waits.items():
                if rr['x'][0]!=1 or rs is None or rs[:2]!=s[:2] or not depends(target,rs):continue
                if row['ns']<=waitends[rk]['ns']<=end['ns'] and rt in matched:entries.update(linked[matched[rt]])
        for f in files_of(writer):
            perfile[f]['blocked'].update(entries)
            perfile[f]['waits'].append(dict(kind={1:'reply',2:'job',3:'publication'}[row['x'][0]],duration_ns=end['ns']-row['ns'],rc=end['x'][0],committed_rounds=len(entries)))
    output=[];attributed=set()
    required={'create','admit','put','publish','settle','close'}
    for f,v in sorted(perfile.items()):
        tags=defaultdict(int)
        for index in v['entries']:tags[str(commits[index][1])]+=1
        attributed.update(v['entries'])
        incomplete_tickets=sum(not {'admit','put','publish','settle'}<=phases for phases in v['tickets'].values())
        missing=sorted(required-v['phases'])
        output.append(dict(export=f[0],ino=f[1],generation=f[2],committed_entry_tags=dict(tags),committed_rounds=len(v['entries']),
                           writer_blocked_rounds=len(v['blocked']),writer_wait_calls=v['waits'],observed_phases=sorted(v['phases']),
                           failed_attempts=v['failed'],scope_errors=v['scope_errors'],incomplete_tickets=incomplete_tickets,missing_phases=missing,
                           accepted_without_observed_commit=v['uncommitted'],
                           entries=[dict(group=i[0],index=i[1],term=commits[i][0],tag=commits[i][1]) for i in sorted(v['entries'])],
                           blocked_entries=[dict(group=i[0],index=i[1],term=commits[i][0],tag=commits[i][1]) for i in sorted(v['blocked'])],
                           lifecycle_complete=not missing and not incomplete_tickets and not v['uncommitted']))
    return dict(verdict='PASS',meaning='causal accounting of supplied roster only; not performance acceptance',files=output,
                index_only_completions=len(index_only),unresolved_index_only_completions=unresolved_index_only,unlinked_inbound_requests=unlinked_requests,unique_committed_entries=len(commits),unassigned_committed_entries=len(set(commits)-attributed),
                accepted_without_observed_commit=uncommitted,phases_additive=False,handoff_latency_us=None,
                unbound_file_scopes=unbound_file_scopes,writer_definition='EFS foreground create/write/fsync/flush request waits; excludes release and kernel/application scheduler claims',
                observation_overhead='NOTRUN',performance_comparable=False,
                live_gates={k:'NOTRUN' for k in ('P1','private_AB','affected_Stage2','P3-G','P3-H','P4')})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,required=True,help='source/session plus admitted participants [[host_hex,pid],...]')
    p.add_argument('captures',type=Path,nargs='+');a=p.parse_args()
    m=json.loads(a.manifest.read_text());raw=[]
    for path in a.captures:
        with path.open('rb') as f:raw.append(f.read(LIMIT+1))
    print(json.dumps(summarize(raw,m['session'],m['source_binding'],m['participants'],m['expected_files']),indent=2,sort_keys=True))
