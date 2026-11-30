"""report_trace_sum.py <log>: the REPORT_LOG of report_smallfiles.py from a tree patched by report_trace_patch.py.

Per file, medians in ms from its first ask (the end of its write()) to: the flush thread taking it, its upload's
record, close()'s flush, close()'s REPORT reply; how many files had a background REPORT (`bg-sent`)."""
import re, sys, collections, statistics as st
from datetime import datetime
ev = collections.defaultdict(dict); files = set(); sup = set(); kick_sent = collections.Counter()
for line in open(sys.argv[1], errors='replace'):
    m = re.match(r'k171a-file ino=(\d+)', line)
    if m: files.add(int(m[1])); continue
    ts = re.match(r'(\S+Z) ', line); t = datetime.strptime(ts[1], '%Y-%m-%dT%H:%M:%S.%fZ').timestamp() * 1000 if ts else None
    m = re.search(r'k171a-suppressed ino=(\d+)', line)
    if m: sup.add(int(m[1])); continue
    for key, pat in (('ask', r'k171a-call line=\d+ f=meta_flush_enqueue ino=(\d+)'), ('deq', r'k171a-deq ino=(\d+)'),
                     ('put', r'dcache ino=(\d+) ci=\d+ put-record'), ('flush', r'k171a-flush ino=(\d+)'),
                     ('bg', r'k171a-snap only=(\d+) sync=0'), ('sync', r'report-irec ino=(\d+) size=\d+ only=\d+ sync=1')):
        m = re.search(pat, line)
        if m: ev[int(m[1])].setdefault(key, t)
rows = [ev[i] for i in files]
def med(a, b, sel=lambda r: True):
    v = [r[b] - r[a] for r in rows if a in r and b in r and sel(r)]
    return f'{st.median(v):.0f} (n={len(v)})' if v else '-'
print(f"files={len(rows)} bg-sent={sum('bg' in r for r in rows)} suppressed-files={len(sup & files)} "
      f"ask>deq={med('ask','deq')} ask>put={med('ask','put')} ask>flush={med('ask','flush')} ask>syncreply={med('ask','sync')} "
      f"deq-before-put={sum('deq' in r and 'put' in r and r['deq'] < r['put'] for r in rows)} "
      f"ask>deq<8ms={sum('deq' in r and 'ask' in r and r['deq'] - r['ask'] < 8 for r in rows)}")
