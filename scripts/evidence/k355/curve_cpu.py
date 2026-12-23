import sys,csv,glob
for r in sys.argv[1:]:
    calls=[tuple(map(float,l.split(','))) for l in open(f'{r}/calls.csv') if l.strip()]
    t0=min(a for a,_ in calls); t1=max(b for _,b in calls)
    s=[x for x in csv.reader(open(f'{r}/sample-10.1.223.61.csv')) if len(x)>=4 and x[0][:1].isdigit()]
    s=[(float(x[0]),float(x[3])) for x in s]
    def at(t):
        best=min(s,key=lambda p: abs(p[0]-t)); return best
    a=at(t0); b=at(t1); e=s[-1]
    print(f"{r}: efsd_cpu_during_calls_s={(b[1]-a[1])/100:.2f} (window {t1-t0:.1f}s) efsd_cpu_drain_s={(e[1]-b[1])/100:.2f}")
