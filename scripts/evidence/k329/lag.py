import re,sys,datetime as dt
d=sys.argv[1]
rows=[]
for l in open(d+"/n2.log"):
    m=re.match(r"(\S+) raft-host: admitted-read-remote group=0 rc=(-?\d+) .*remote_index=(\d+) term=\d+ applied=(\d+)",l)
    if m: rows.append((dt.datetime.fromisoformat(m[1][:-1]).timestamp(),int(m[3]),int(m[4])))
lag=sorted(i-a for _,i,a in rows)
if rows:
    t0,t1=rows[0][0],rows[-1][0]
    a0,a1=rows[0][2],rows[-1][2]
    print("n2 g0 follower proof failures n=%d span=%.0fs lag entries p10=%d p50=%d p90=%d apply rate=%.0f/s"%(len(rows),t1-t0,lag[len(lag)//10],lag[len(lag)//2],lag[len(lag)*9//10],(a1-a0)/max(t1-t0,1)))
else: print("no failures")
