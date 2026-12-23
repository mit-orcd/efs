import csv,sys,collections
d=sys.argv[1]
gc=list(csv.DictReader(open(f'{d}/gc.csv')))
t0=float(open(f'{d}/summary.txt').read().split('"t_calls_end": ')[1].split('}')[0]) if False else None
import json
s=json.load(open(f'{d}/summary.txt')) if False else None
for m in sorted({r['member'] for r in gc}):
    rows=[r for r in gc if r['member']==m]
    j0=next((float(r['t']) for r in rows if int(r['journal_records'])==0 and float(r['t'])>0 and any(int(x['journal_records'])>0 for x in rows if float(x['t'])<float(r['t']))),None)
    p0=next((float(r['t']) for r in rows if int(float(r['reclaim_pending_bytes']))==0 and any(int(float(x['reclaim_pending_bytes']))>0 for x in rows if float(x['t'])<float(r['t']))),None)
    samp=list(csv.reader(open(f"{d}/sample-{m.split(':')[0]}.csv")))
    samp=[r for r in samp[1:] if len(r)>=3]
    last_change=None; prev=None
    for r in samp:
        if prev is not None and r[1]!=prev: last_change=float(r[0])
        prev=r[1]
    print(m, 'journal_empty', round(j0-p0,1) if j0 and p0 else None, 'pending0_t', p0 and round(p0,1), 'journal0_t', j0 and round(j0,1), 'df_inodes_last_change', last_change and round(last_change,1), 'df_settles_after_journal0_s', last_change and j0 and round(last_change-j0,1))
