#!/usr/bin/env python3
"""Audit retained task-only records and summarize complete off-CPU pairs.
Durations include runqueue delay; stacks identify schedule-out context only.
"""
import argparse
import bisect
from collections import Counter,defaultdict
import json
from pathlib import Path
from stage_a_perf import load_records
p=argparse.ArgumentParser(description=__doc__);p.add_argument('capture');p.add_argument('--kallsyms',required=True);a=p.parse_args()
symbols=[]
for line in Path(a.kallsyms).read_text().splitlines():
    v=line.split()
    if len(v)>=3 and int(v[0],16):symbols.append((int(v[0],16),v[2]))
symbols.sort();addresses=[x[0] for x in symbols]
def symbol(ip):
    i=bisect.bisect_right(addresses,ip)-1
    return symbols[i][1] if i>=0 and ip>=0xffff800000000000 and ip<0xfffffffffffff000 else None
meta,rows=load_records(a.capture);roles={r['tid']:r['role'] for r in meta['tasks']}
stacks={};pending={};groups=defaultdict(list);counts=Counter();wb=[];unmatched_in=0
for r in rows:
    tid=r['tid']
    if r['event']=='sample':
        if r['kind']=='context':stacks[tid]=(r['time_ns'],tuple(x for x in map(symbol,r['kernel_ips']) if x))
        else:wb.append(r['writeback'])
    elif r['event']=='switch':
        if r['out']:
            st=stacks.get(tid)
            # Kernel event and switch record must describe this same sched-out.
            stack=st[1] if st and 0<=r['time_ns']-st[0]<=1000000 else ('UNMATCHED_SAMPLE',)
            pending[tid]=(r['time_ns'],stack,r['preempt'])
        elif tid in pending:
            start,stack,preempt=pending.pop(tid);ms=(r['time_ns']-start)/1e6
            if ms<0:raise RuntimeError('negative interval')
            groups[(roles[tid],stack,preempt)].append(ms)
        else:unmatched_in+=1
    else:counts[r['event']]+=1
result=[]
for (role,stack,preempt),values in groups.items():
    values.sort();result.append(dict(role=role,stack=stack,preempt=preempt,count=len(values),sum_ms=sum(values),mean_ms=sum(values)/len(values),p50_ms=values[len(values)//2],p95_ms=values[min(len(values)-1,int(len(values)*.95))]))
result.sort(key=lambda x:x['sum_ms'],reverse=True)
print(json.dumps(dict(lost_total=meta['lost_total'],records=len(rows),unmatched_switch_in=unmatched_in,unclosed_switch_out=len(pending),other_record_counts=counts,writeback_samples=wb,offcpu_groups=result),indent=2))
