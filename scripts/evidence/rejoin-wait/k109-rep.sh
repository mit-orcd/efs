#!/bin/bash
# k109-rep.sh ROUNDS PAR TREE...: one case (K109_CASE, default --sigstop --runs 1) of the K109 driver, PAR at once per tree, trees interleaved.
# TREE is a built tree (gate.sh's DIR/tree); results in $O/results, one log per run. Failed runs keep $O/t/<run>.
# With stacks: python3 k109-dbg-patch.py TREE..., then K109_DRIVER=k109_dbg.py K109_CASE='--sigstop --runs 1 --keep';
# K109_DUMP_AT='10 42' also samples the orderly stops. Ends with the count of forced stops and, per dump time, of the
# dumps with a thread in both host_sender and efs_conn_declare (a Raft sender dialing). Build and commands: the page,
# docs/status/2026-12/rejoin-wait-20261201.md.
O=${O:-/tmp/efs-gate-k109rep}; mkdir -p $O; R=$1; P=$2; shift 2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
for r in $(seq $R); do
    for t in "$@"; do n=$(basename $(dirname $t))
        for p in $(seq $P); do
            ( mkdir -p $O/t/$n-$r-$p; s=$(date +%s.%N)
              TMPDIR=$O/t/$n-$r-$p setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
                  sh -c "ip link set lo up && cd $t && exec timeout 200 python3 tests/live/${K109_DRIVER:-k109_stalled_member_unmount.py} ${K109_CASE:---sigstop --runs 1}" > $O/$n-$r-$p.log 2>&1
              rc=$?; echo "$n $r $p rc=$rc s=$(echo "$(date +%s.%N) - $s" | bc) $(grep -o 'node 1 stopped with .*exit [0-9-]* in [0-9.]* s' $O/$n-$r-$p.log | grep -o 'exit.*') $(grep -o 'outcome=forced rc=[0-9]* phase=[a-z-]*' $O/$n-$r-$p.log | head -1)" >> $O/results
              [ $rc = 0 ] && ~/bin/edelete --force --delete $O/t/$n-$r-$p >/dev/null 2>&1 ) &
        done
    done
    wait
done
python3 - $O >> $O/results <<'PY'
import collections, re, sys
from pathlib import Path
O = Path(sys.argv[1])
runs = [l for l in (O / 'results').read_text().split('\n') if ' rc=' in l]
print('runs %d, failed %d, forced stops %d' % (len(runs), sum(' rc=0 ' not in l for l in runs), sum('outcome=forced' in l for l in runs)))
dumps, dialing = collections.Counter(), collections.Counter()
for log in O.glob('*.log'):
    for part in log.read_text(errors='replace').split('STACKS node 1, ')[1:]:
        at = part.split(' ', 1)[0]
        threads = re.split(r'^TID ', part.split('NODE1 LOG')[0], flags=re.M)
        dumps[at] += 1
        dialing[at] += any('host_sender' in t and 'efs_conn_declare' in t for t in threads)
for at in sorted(dumps, key=float):
    print('dumps %s s after SIGTERM: %d, with a sender dialing: %d' % (at, dumps[at], dialing[at]))
PY
echo REP-DONE >> $O/results
