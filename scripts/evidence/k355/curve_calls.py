import sys,statistics as st
for r in sys.argv[1:]:
    try: rows=[tuple(map(float,l.split(','))) for l in open(f'{r}/calls.csv') if l.strip()]
    except OSError: print(r,'no calls.csv'); continue
    d=[(b-a)*1000 for a,b in rows]; t0=min(a for a,_ in rows)
    d_sorted=sorted(d); n=len(d)
    q=lambda p: d_sorted[min(n-1,int(p*n))]
    third=[d[i*n//3:(i+1)*n//3] for i in range(3)]
    print(f"{r}: calls={n} median_ms={st.median(d):.2f} p95_ms={q(.95):.2f} max_ms={max(d):.1f} total_s={max(b for _,b in rows)-t0:.1f} first_third_med={st.median(third[0]):.2f} mid_third_med={st.median(third[1]):.2f} last_third_med={st.median(third[2]):.2f}")
