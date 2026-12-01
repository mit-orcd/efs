#!/bin/bash
# stop-rep.sh ROUNDS BASE_TREE BRANCH_TREE: the given cluster tests (STOP_TESTS), each tree's run of a test beside the
# other's; the trees' harness logs every Cluster.stop_all duration and every member's exit status at its stop
# (EFS_STOPLOG). Keep O short: Unix socket paths are under it. Patches tests/k33_daemons.py in the two BUILT TREES (never a checkout) and restores it. $O/results.
O=${O:-/tmp/efs-gate-stoprep}; mkdir -p $O/t; R=$1; A=$2; B=$3
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
TESTS=${STOP_TESTS:-"test_mount_silent_member test_k176_full_store test_k109_stalled_member_unmount test_d4_plateau test_k35_fsync_degraded test_k48_readdir test_e3_catchup:3 test_k22_snapshot_import"}
for t in $A $B; do
    cp $t/tests/k33_daemons.py $t/tests/k33_daemons.py.orig
    cat >> $t/tests/k33_daemons.py <<'PY'


def _log(text):
    with open(os.environ.get('EFS_STOPLOG', os.devnull), 'a') as f:
        f.write(text + '\n')


def _logged(fn):
    def stop_all(self):
        procs = dict(self.procs)
        t = time.monotonic()
        fn(self)
        if procs:
            _log('stop_all %.3f members=%d rc=%s' % (time.monotonic() - t, len(procs), ','.join(str(p.poll()) for p in procs.values())))
    return stop_all


Cluster.stop_all = _logged(Cluster.stop_all)
PY
done
for r in $(seq $R); do
    for t in $A $B; do n=$(basename $(dirname $t))
        for spec in $TESTS; do name=${spec%:*}; arg=; [ $name = $spec ] || arg=${spec#*:}
            ( d=$O/t/$(printf %s "$n-$name" | cksum | cut -c1-6)$r; mkdir -p $d; s=$(date +%s.%N)
              TMPDIR=$d EFS_STOPLOG=$O/$n-$name-$r.stop setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
                  sh -c "ip link set lo up && cd $t && exec timeout 600 python3 tests/$name.py $arg" > $O/$n-$name-$r.log 2>&1
              rc=$?; echo "$n $name $r rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc)" >> $O/results
              [ $rc = 0 ] && ~/bin/edelete --force --delete $d >/dev/null 2>&1 ) &
        done
    done
    wait
done
for t in $A $B; do mv $t/tests/k33_daemons.py.orig $t/tests/k33_daemons.py; done
python3 - $O $(basename $(dirname $A)) $(basename $(dirname $B)) <<'PY'
import re, statistics, sys
from pathlib import Path
O, a, b = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
res = {}
for line in (O / 'results').read_text().split('\n'):
    if line:
        n, name, r, rc, s = line.split()
        res.setdefault((name, n), []).append((int(rc[3:]), float(s[2:]), r))
for name in sorted({k[0] for k in res}):
    for n in (a, b):
        runs = res.get((name, n), [])
        stops, codes = [], []
        for rc, s, r in runs:
            p = O / f'{n}-{name}-{r}.stop'
            lines = p.read_text().split('\n') if p.exists() else []
            got = [(float(x.split()[1]), x.split('rc=')[1].split(',')) for x in lines if x.startswith('stop_all')]
            stops.append(sum(g[0] for g in got))
            codes += [c for g in got for c in g[1]]
        print('%-34s %-18s fail %d of %d; test s %s; stop_all sum per run %s; member exits %s' % (
            name, n, sum(x[0] != 0 for x in runs), len(runs), [round(x[1], 1) for x in runs],
            [round(x, 1) for x in stops], {c: codes.count(c) for c in sorted(set(codes))}))
PY
echo STOP-REP-DONE
