#!/bin/sh
# sh perf_sites.sh <record dir of run_rates_profile.sh (<out>/record/rate)> <head tree's efs-fuse>
# K220: keeps the call chains of the record series as text (<run>.perf.data.txt.gz) and names the source line in
# efs_client_stat_local under which the non-root mount's threads stopped (context-switch samples) or ran (cpu samples).
cd "$1" || exit 2
ls *.perf.data | xargs -P 12 -I{} sh -c 'perf script --no-inline -i "{}" -F event,ip,sym,symoff 2>/dev/null | gzip > "{}.txt.gz"'
echo "texts $(ls *.txt.gz | wc -l)"
EXE=$2 python3 - <<'PY'
import collections, glob, gzip, os, re, subprocess
exe = os.environ['EXE']
base = [int(x.split()[0], 16) for x in subprocess.check_output(['nm', exe], universal_newlines=True).splitlines()
        if x.split()[-1] == 'efs_client_stat_local'][0]
got = collections.Counter()
for p in glob.glob('rate-after-nonroot-*.perf.data.txt.gz'):
    event, off = None, None
    for line in gzip.open(p, 'rt'):
        s = line.strip()
        if not s:
            if off is not None:
                got[event, off] += 1
            off = None
        elif s.endswith(':'):
            event, off = ('switch' if 'context-switches' in s else 'cpu'), None
        else:
            m = re.search(r'\befs_client_stat_local\+0x([0-9a-f]+)', s)
            if m and off is None:
                off = int(m.group(1), 16)
for event in ('switch', 'cpu'):
    total = sum(v for (e, _), v in got.items() if e == event)
    where = collections.Counter()
    for (e, off), v in got.items():
        if e == event:
            out = subprocess.check_output(['addr2line', '-f', '-i', '-e', exe, hex(base + off - 1)],
                                          universal_newlines=True).split('\n')
            where[' <- '.join('%s %s' % (out[i], out[i + 1].split('/src/')[-1].split(' ')[0])
                              for i in range(0, len(out) - 1, 2))] += v
    print(event, 'samples with efs_client_stat_local:', total)
    for k, v in where.most_common(8):
        print('  %5.1f%%  %s' % (100 * v / total, k))
PY
