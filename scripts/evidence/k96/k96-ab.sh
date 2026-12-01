#!/bin/bash
# k96-ab.sh ROUNDS DEVEL_TREE BRANCH_TREE: tests/test_k96_status_slots_live.py alone, one run at a time, three arms
# rotated: devel's tree; BRANCH_TREE (devel plus the stop-all tests/k33_daemons.py); BRANCH_TREE without the test's own
# SIGTERM loop. Each arm in a private namespace and outside it (ports 18500 to 18599). Both trees are built copies,
# never a checkout: devel b781e3508, and the same with tests/k33_daemons.py of 5398f8065; their harness is patched to
# log stop_all seconds. Results in $O/results and a median table. Not on a gate host; about 8 minutes.
O=${O:-/tmp/efs-gate-k96ab}; mkdir -p $O/t; R=$1; A=$2; B=$3
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
python3 - $B/tests <<'PY'
import sys
from pathlib import Path
d = Path(sys.argv[1]); t = (d / 'test_k96_status_slots_live.py').read_text()
a = '''    # Signal all three before waiting for any, so that their shutdowns overlap instead of adding up.
    for p in c.procs.values():
        p.send_signal(signal.SIGTERM)
'''
assert t.count(a) == 1
(d / 'k96_noloop.py').write_text(t.replace(a, ''))
PY
for t in $A $B; do
    cat >> $t/tests/k33_daemons.py <<'PY'


def _logged(fn):
    def stop_all(self):
        procs = dict(self.procs)
        t = time.monotonic()
        fn(self)
        with open(os.environ.get('EFS_STOPLOG', os.devnull), 'a') as f:
            f.write('stop_all %.3f rc=%s\n' % (time.monotonic() - t, ','.join(str(p.poll()) for p in procs.values())))
    return stop_all


Cluster.stop_all = _logged(Cluster.stop_all)
PY
done
one() {  # arm tree test net round
    local d=$O/t/r; mkdir -p $d; local log=$O/$1-$4-$5 s=$(date +%s.%N)
    if [ $4 = ns ]; then
        (cd $2 && TMPDIR=$d EFS_STOPLOG=$log.stop setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
            sh -c "ip link set lo up && exec timeout 300 python3 tests/$3") > $log.log 2>&1
    else
        (cd $2 && TMPDIR=$d EFS_STOPLOG=$log.stop EFS_EVIDENCE_PORTS=18500-18599 EFS_EVIDENCE_REUSE=1 timeout 300 python3 tests/$3) > $log.log 2>&1
    fi
    local rc=$?
    echo "$1 $4 $5 rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc) $(cat $log.stop 2>/dev/null)" >> $O/results
}
for r in $(seq $R); do
    for net in ns host; do
        for k in 0 1 2; do
            case $(( (k + r) % 3 )) in
            0) one devel $A test_k96_status_slots_live.py $net $r;;
            1) one branch $B test_k96_status_slots_live.py $net $r;;
            2) one noloop $B k96_noloop.py $net $r;;
            esac
        done
    done
done
python3 - $O <<'PY'
import statistics, sys
rows = {}
for l in open(sys.argv[1] + '/results'):
    f = l.split()
    if len(f) > 6:
        rows.setdefault((f[1], f[0]), []).append((f[3], float(f[4][2:]), float(f[6]), f[7]))
for k in sorted(rows):
    v = rows[k]; s = [x[1] for x in v]; st = [x[2] for x in v]; codes = [c for x in v for c in x[3][3:].split(',')]
    print('%-5s %-7s n=%d fail=%d test s median %.1f (%.1f to %.1f), over 10 s: %d; stop_all median %.2f; exits %s' % (
        k[0], k[1], len(v), sum(x[0] != 'rc=0' for x in v), statistics.median(s), min(s), max(s), sum(x > 10 for x in s),
        statistics.median(st), {c: codes.count(c) for c in sorted(set(codes))}))
PY
echo AB-DONE
