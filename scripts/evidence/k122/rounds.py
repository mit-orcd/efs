#!/usr/bin/env python3
"""K122: per run of multi8, the slow REPORT calls that scripts/evidence/k122/slow_report_print.py printed.
usage: rounds.py EFS_STORE_ROOT (the runs' mount logs stay there)."""
import glob, os, re, sys

cl=sorted(glob.glob(os.path.join(sys.argv[1], "c-*")),key=lambda d:os.path.getmtime(d+"/ma.log"))
tot=[]
for i,d in enumerate(cl):
    rows=[]
    for f in ("ma.log","mb.log"):
        for l in open(os.path.join(d,f),errors="replace"):
            m=re.search(r"report-slow ino=\d+ rounds=(\d+) stale=(\d+) busy=(\d+) ms=(\d+) rpc_ms=(\d+) replay_ms=(\d+) sleep_ms=(\d+) recs=(\d+) rc=(-?\d+)",l)
            if m: rows.append(tuple(map(int,m.groups())))
    w=max(rows,key=lambda x:x[3]) if rows else None
    print(i,os.path.basename(d),"slow=%d over8s=%d"%(len(rows),sum(x[3]>=8000 for x in rows)),"" if not w else "longest ms=%d rounds=%d stale=%d busy=%d aborted-etc=%d rpc=%d replay=%d sleep=%d rest=%d rc=%d"%(w[3],w[0],w[1],w[2],w[0]-w[1]-w[2],w[4],w[5],w[6],w[3]-w[4]-w[5]-w[6],w[8]))
    tot+=rows
for name,sel in (("over 8 s",[x for x in tot if x[3]>=8000]),("2-8 s",[x for x in tot if x[3]<8000])):
    if not sel: continue
    T=sum(x[3] for x in sel); R=sum(x[0] for x in sel)
    print(name,"calls",len(sel),"rounds",min(x[0] for x in sel),"-",max(x[0] for x in sel),"stale/rounds %d%%"%(100*sum(x[1] for x in sel)//R),"busy",sum(x[2] for x in sel),"ms/round %.0f"%(T/R),"rpc %d%% replay %d%% sleep %d%%"%tuple(100*sum(x[i] for x in sel)//T for i in (4,5,6)),"rc!=0",sum(x[8]!=0 for x in sel))
