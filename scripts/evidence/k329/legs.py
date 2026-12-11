# K329: time per commit of a rights change, from a tree with legs.patch. Usage: legs.py OUT  (OUT/<1..3>/cluster/n<1..3>.log)
import re,sys,collections
base=sys.argv[1]
def pct(v,p): v=sorted(v); return v[min(len(v)-1,len(v)*p//100)]
leg=collections.defaultdict(list); proof=collections.defaultdict(list); served=collections.defaultdict(list)
for r in "123":
    for n in "123":
        last={}
        for l in open("%s/%s/cluster/n%s.log"%(base,r,n),errors="replace"):
            m=re.search(r"k329 leg ino=(\d+) op=(\w+) group=(\d) lead=(\d) rc=(-?\d+) ms=(\d+)",l)
            if m: leg[(m[2],"local" if m[4]=="1" else "forwarded", "ok" if m[5]=="0" else "rc="+m[5])].append(int(m[6]));continue
            m=re.search(r"k329 proof ino=(\d+) op=(\w+) rc=(-?\d+) ms=(\d+)",l)
            if m:
                proof[(m[2],"ok" if m[3]=="0" else "rc="+m[3])].append(int(m[4]))
                last[(m[1],m[2])]=(int(m[3]),int(m[4]));continue
            m=re.search(r"k329 served ino=(\d+) op=(\w+) rc=(-?\d+) ms=(\d+)",l)
            if m:
                p=last.pop((m[1],m[2]),None)
                if p and p[0]==0: served[(m[2],"ok" if m[3]=="0" else "rc="+m[3])].append(int(m[4])-p[1])
def show(title,d):
    print(title)
    for k,v in sorted(d.items()):
        print("  %-28s n=%5d p50=%5d p90=%5d max=%5d total=%6.0f s"%(" ".join(k),len(v),pct(v,50),pct(v,90),max(v),sum(v)/1000))
show("leg (caller: one of the two commits)",leg)
show("source proof",proof)
show("after the proof: propose and apply",served)
