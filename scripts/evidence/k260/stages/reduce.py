#!/usr/bin/env python3
# reduce.py EVFILE   events of the private buffer-stage hooks (see the K260 buffer-stage page)
import sys, struct, collections
ev = struct.Struct("II5Q")
with open(sys.argv[1], "rb") as fh:
    n = struct.unpack("Q", fh.read(8))[0]; assert n <= 4 << 20, "event table full"
    E = [x for x in ev.iter_unpack(fh.read(n * ev.size)) if x[0]]
def pct(v, p): return v[min(len(v) - 1, int(p * len(v)))] if v else 0
INS, PUTS, PUTE, SENT, COMMIT, ADMIT, REP = 20, 21, 22, 23, 24, 13, 14
first = collections.defaultdict(dict); count = collections.Counter(); failed = 0
for e in E:
    k, ci, t = e[0], e[1], e[2]
    if not INS <= k <= COMMIT: continue
    count[k] += 1
    if k == PUTE and e[3]: failed += 1; continue
    first[ci][k] = min(t, first[ci].get(k, t))
full = [c for c in first.values() if len(c) == 5]
t0 = min(c[INS] for c in full); t1 = max(c[COMMIT] for c in full); span = (t1 - t0) / 1e9
print("chunks=%d with all five points=%d span_s=%.2f puts=%d failed_puts=%d sends=%d commits=%d" %
      (len(first), len(full), span, count[PUTS], failed, count[SENT], count[COMMIT]))
stages = (("dirty, no upload yet", INS, PUTS), ("uploading", PUTS, PUTE), ("stored, not in a REPORT", PUTE, SENT), ("in a REPORT", SENT, COMMIT))
total = 0
for name, a, b in stages:
    d = sorted(max(0, c[b] - c[a]) / 1e6 for c in full); mean_n = sum(d) / 1e3 / span; total += mean_n
    print("%-24s mean_ms=%7.1f p50=%7.1f p99=%7.1f  chunks held on average=%6.0f" % (name, sum(d) / len(d), pct(d, .5), pct(d, .99), mean_n))
print("all four: chunks held on average=%.0f (%.0f MiB)" % (total, total / 8))
# counts every 100 ms, summarised per fifth of the run
steps = int(span * 10) + 1
cnt = [[0] * steps for _ in stages]
for i, (_, a, b) in enumerate(stages):
    for c in full:
        for s in range((c[a] - t0) // 10**8 + 1, (max(c[a], c[b]) - t0) // 10**8 + 1):
            if s < steps: cnt[i][s] += 1
for f in range(5):
    r = range(f * steps // 5, max(f * steps // 5 + 1, (f + 1) * steps // 5))
    print("fifth %d: " % (f + 1) + " ".join("%s=%d" % (x, sum(cnt[i][s] for s in r) / len(r)) for i, x in enumerate(("dirty", "up", "stored", "report"))))
ad = [e for e in E if e[0] == ADMIT]
used = sorted((e[4] + e[5]) / 2**20 for e in ad)
print("buffer at write() admission: live+reserved MiB p10=%.0f p50=%.0f p90=%.0f limit=%.0f" % (pct(used, .1), pct(used, .5), pct(used, .9), ad[0][6] / 2**20))
w = sorted(e[3] / 1e6 for e in ad)
print("buffer gate: calls=%d total_s=%.2f >=1ms=%d" % (len(w), sum(w) / 1e3, sum(x >= 1 for x in w)))
R = [e for e in E if e[0] == REP]
pts = [(e[4], e[3] / 1e6) for e in R]
mx = sum(x for x, _ in pts) / len(pts); my = sum(y for _, y in pts) / len(pts)
sxx = sum((x - mx) ** 2 for x, _ in pts); b = sum((x - mx) * (y - my) for x, y in pts) / sxx; a = my - b * mx
r2 = 1 - sum((y - a - b * x) ** 2 for x, y in pts) / sum((y - my) ** 2 for _, y in pts)
iv = sorted((e[2], e[2] + e[3]) for e in R); busy = 0; end = 0
for s, f in iv:
    busy += max(0, f - max(s, end)); end = max(end, f)
print("REPORT sends n=%d (sync %d) records mean=%.0f total=%d send_ms mean=%.2f fit: %.2f + %.4f*records ms r2=%.2f" %
      (len(R), sum(e[1] for e in R), mx, sum(x for x, _ in pts), my, a, b, r2))
print("a send was in flight %.2f s of %.2f s; sum of sends %.2f s; records/s over the span %.0f" % (busy / 1e9, span, sum(e[3] for e in R) / 1e9, len(full) / span))
A = [e for e in E if e[0] == 25]
if A:
    n = sum(e[1] for e in A); loop = sum(e[3] for e in A) / 1e9; rest = sum(e[4] for e in A) / 1e9
    print("after an OK answer: n=%d release loop %.2f s (%.4f ms/record, mean %.2f ms, max %.1f ms), rest %.2f s" %
          (len(A), loop, loop * 1e3 / n, loop * 1e3 / len(A), max(e[3] for e in A) / 1e6, rest))
# what is in flight, over the span: uploads and REPORT sends together
edges = collections.defaultdict(lambda: [0, 0])
for c in full:
    edges[c[PUTS]][0] += 1; edges[c[PUTE]][0] -= 1
for e in R:
    edges[e[2]][1] += 1; edges[e[2] + e[3]][1] -= 1
puts = rep = 0; prev = t0; tm = collections.Counter()
for t in sorted(edges):
    a, b = max(prev, t0), min(t, t1)
    if b > a:
        tm["puts %s, %s" % ("none" if not puts else "1-23" if puts < 24 else "24-31" if puts < 32 else "32+", "REPORT" if rep else "no REPORT")] += b - a
    puts += edges[t][0]; rep += edges[t][1]; prev = t
for k, v in sorted(tm.items()):
    print("in flight: %-24s %5.2f s" % (k, v / 1e9))
big = sorted((e[4] for e in R), reverse=True)
acc = 0
for i, r in enumerate(big):
    acc += r
    if acc * 2 >= sum(big): break
print("REPORT size: max=%d; the %d largest of %d REPORTs carry half the records (each >= %d)" % (big[0], i + 1, len(big), big[i]))
# upload concurrency, and what the buffer holds while no upload runs and a REPORT is in flight
pts = collections.defaultdict(lambda: [0, 0, 0, 0, 0])  # dirty, up, stored, report, send in flight
for c in full:
    for i, (_, a, b) in enumerate(stages):
        pts[c[a]][i] += 1; pts[max(c[a], c[b])][i] -= 1
for e in R:
    pts[e[2]][4] += 1; pts[e[2] + e[3]][4] -= 1
now = [0] * 5; prev = t0; most = 0; hist = collections.Counter(); held = [0] * 4; idle = 0
for t in sorted(pts):
    a, b = max(prev, t0), min(t, t1)
    if b > a:
        hist[now[1]] += b - a
        if now[1] == 0 and now[4]:
            idle += b - a
            for i in range(4): held[i] += now[i] * (b - a)
    for i in range(5): now[i] += pts[t][i]
    most = max(most, now[1]); prev = t
print("uploads in flight: max=%d, time at max-ish: " % most + " ".join("%d:%.1fs" % (k, v / 1e9) for k, v in hist.most_common(4)))
print("while no upload runs and a REPORT is in flight (%.2f s) the chunks held average: dirty=%d stored=%d report=%d" %
      (idle / 1e9, held[0] / max(1, idle), held[2] / max(1, idle), held[3] / max(1, idle)))
