import sys,itertools,glob
for p in sorted(glob.glob(sys.argv[1])):
    s=open(p).read()
    if not s: continue
    runs=[(k,len(list(g))) for k,g in itertools.groupby(s)]
    L=[n for _,n in runs]
    last={};gaps=[]
    for i,(k,_) in enumerate(runs):
        if k in last: gaps.append(i-last[k]-1)
        last[k]=i
    gaps.sort()
    m=len(set(s))
    print(p.split('/')[-1],"mounts",m,"records",len(s),"turns",len(runs),"mean run",round(sum(L)/len(L),1),"max run",max(L),
      "other-mount turns between own turns: median",gaps[len(gaps)//2] if gaps else '-',"min",gaps[0] if gaps else '-',"max",gaps[-1] if gaps else '-')
