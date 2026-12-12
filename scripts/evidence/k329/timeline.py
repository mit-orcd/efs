import re,sys,glob,collections,datetime as D
run=sys.argv[1]
d=re.search(r"^run directory (\S+)",open(run).read(),re.M)
d=d[1]+"/cluster"
st=re.search(r"STAT open returned=(\S+) seconds=([\d.]+) ended=(\S+)",open(run).read())
t=lambda s:D.datetime.strptime(s,"%Y-%m-%dT%H:%M:%S.%fZ")
cr=open(d+"/creator.log").read().splitlines()
# the held file: the one the creator patched at offset 8192
I=next(re.search(r"ino=(\d+)",l)[1] for l in cr if "patch off=8192 len=4096" in l)
t0=next(t(l.split()[0]) for l in cr if "ino=%s "%I in l and "patch off=8192" in l)
print("STAT",st[1],st[2],"ino",I)
ev=[]
for f in ["other","creator","n1","n2","n3"]:
    for l in open(d+"/%s.log"%f):
        if re.search(r"ino=%s\b"%I,l) or (f=="other" and "attr-giveup" in l):
            if re.search(r"k329 (queue|next|schedule|mview)|dcache ino=\d+ ci=\d+ patch",l): continue
            ev.append(((t(l.split()[0])-t0).total_seconds(),f,l.split(" ",1)[1].strip()[:150]))
ev.sort()
last=None; n=0
for s,f,l in ev:
    key=(f,re.sub(r"ms=\d+|n=\d+|[0-9a-f]{6,}","",l))
    if key==last: n+=1; continue
    if n: print("          ... repeated %d more"%n)
    last=key; n=0
    if -1<s<75: print("%6.1f %-7s %s"%(s,f,l))
for kind in ["session-admit","admit","fragments"]:
    v=[(f,int(m[1]),int(m[2])) for f in ["creator","n1","n2","n3"] for l in open(d+"/%s.log"%f) for m in [re.search(r"k329 %s ino=\d+ rc=(-?\d+) ms=(\d+)"%kind,l)] if m]
    c=collections.Counter(x[1] for x in v); ms=sorted(x[2] for x in v)
    if v: print(kind,"all files: n=%d by rc %s ms p50=%d p90=%d max=%d"%(len(v),dict(c),ms[len(ms)//2],ms[len(ms)*9//10],ms[-1]))
P=[l for f in ["n1","n2","n3"] for l in open(d+"/%s.log"%f) if "k329 status-" in l]
print("status failures:",collections.Counter(re.sub(r"\S+Z ","",re.sub(r"ms=\d+|behind=\d+","",l)).strip() for l in P).most_common(6))
beh=[int(x) for l in P for x in re.findall(r"behind=(\d+)",l)]
ms=sorted(int(re.search(r"ms=(\d+)",l)[1]) for l in P)
if ms: print("status failure ms p50",ms[len(ms)//2],"max",ms[-1],"; entries behind p50",sorted(beh)[len(beh)//2] if beh else "-","max",max(beh) if beh else "-")
