#!/bin/bash
# stop-latency.sh TREE: how long server_stop_rejoin() takes in test_heartbeat_shutdown.py (two stops per run), PAR
# copies of the unit at once, ROUNDS rounds, plain and TSan flags. TREE is a source tree (the unit compiles itself); a
# printing copy of the unit, bound 0.8 s so a slow stop is recorded, is written to TREE/tests/_hb_latency.py and
# removed. Logs in $O. Not on a gate host.
O=${O:-/tmp/efs-gate-hblat}; PAR=${PAR:-48}; ROUNDS=${ROUNDS:-5}
mkdir -p $O/tmp; cd $1 || exit 2
python3 - <<'PY' || exit 2
import re
from pathlib import Path
t = Path('tests/test_heartbeat_shutdown.py').read_text()
t, n = re.subn(r'server_stop_rejoin\(&server\);\n  assert\(now\(\)-t<[0-9.]+', lambda m:
    'server_stop_rejoin(&server);double d=now()-t;\n  printf("rejoin-stop %d %.6f\\n",announce,d);fflush(stdout);\n  assert(d<0.8', t)
assert n == 1
Path('tests/_hb_latency.py').write_text(t)
PY
for v in plain TSAN; do
    for r in $(seq $ROUNDS); do
        for i in $(seq $PAR); do
            ( env TMPDIR=$O/tmp EFS_TEST_$v=1 timeout 600 python3 tests/_hb_latency.py > $O/$v-$r-$i.log 2>&1; echo $? > $O/$v-$r-$i.rc ) &
        done
        wait
    done
done
rm -f tests/_hb_latency.py
python3 - $O <<'PY'
import re, statistics, sys
from pathlib import Path
O = Path(sys.argv[1])
for v in ('plain', 'TSAN'):
    runs = list(O.glob(v + '-*.rc'))
    s = [(int(a), float(b)) for f in O.glob(v + '-*.log') for a, b in re.findall(r'^rejoin-stop (\d) ([\d.]+)$', f.read_text(errors='replace'), re.M)]
    x = sorted(d for a, d in s)
    print('%-5s runs %d, failed %d, stops %d: median %.6f, p99 %.6f, max %.6f s (before the first attempt %.6f, between two %.6f)' % (
        v, len(runs), sum(f.read_text().strip() != '0' for f in runs), len(x), statistics.median(x), x[int(len(x) * .99)], x[-1],
        max(d for a, d in s if a == 0), max(d for a, d in s if a == 1)))
PY
echo LATENCY-DONE
