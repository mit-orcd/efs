#!/bin/bash
# Stage 2 readiness shake-out on one ORCD host: confinable candidate groups, one candidate_run.py attempt each, in order.
# Run in screen after build.sh. Usage: run_groups.sh SHA9 GROUP... Nothing is qualified.
# The groups file is a private copy of the candidate tree's, with only port options added (diff saved beside the logs).
# Environment: RDMA_DEV, RDMA_IP (groups ending R). A listener outside 19300-19399 stops the attempt (portwatch.py).
set -u
SHA=$1; shift
W=/tmp/efs-stage2-work D=/tmp/efs-stage2-work/fuse S=/tmp/efs-stage2-src
A=$HOME/efs-artifacts/stage2-readiness-20261129
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
mkdir -p $A /tmp/efs-stage2-run
Q='--port-base 19300 --private-port-base 19310 --fixture a13_port_offset=60'
python3 - $S/scripts/candidate_groups.tsv $W/groups.tsv "$Q" <<'EOF' || exit 1
import sys
src, dst, q = sys.argv[1:]
out = []
for line in open(src).read().split('\n'):
    g = line.split('\t')[0]
    new = line
    if g == 'K125':
        new = line.replace('--port 19500', '--port 19300')
    elif g == 'K111':
        new = line.replace('--port 19600', '--port 19300').replace('--port 19650', '--port 19350')
    elif g in ('Q6T', 'Q6R', 'Q9T', 'Q9R'):
        new = line.replace(' --candidate ', f' {q} --candidate ')
    assert (new != line) == (g in ('K125', 'K111', 'Q6T', 'Q6R', 'Q9T', 'Q9R')), g
    out.append(new)
open(dst, 'w').write('\n'.join(out))
EOF
diff $S/scripts/candidate_groups.tsv $W/groups.tsv > $A/groups.tsv.diff
for G in "$@"; do
  case $G in
    DC) X="--copy-to $A/dc-copy"; T=tcp ;;
    K125|K111|Q6T|Q9T) X=; T=tcp ;;
    Q6R|Q9R) X="--rdma-dev ${RDMA_DEV:?} --rdma-ip ${RDMA_IP:?}"; T=rdma ;;
    *) echo "$G: not a group this script confines" | tee -a $A/runs.log; continue ;;
  esac
  export TMPDIR=/tmp/efs-stage2-tmp-$G
  R=/tmp/efs-stage2-run/$G
  mkdir $TMPDIR && [ ! -e $R ] || { echo "$G SETUP: $TMPDIR or $R exists" | tee -a $A/runs.log; continue; }
  # --groups also runs every other group of every row naming $G: skip all others, and check that before starting
  SKIP=$(awk -F'\t' -v g=$G '!/^#/ && NF>1 && $1!="group" && $1!=g {printf "%s%s", s, $1; s=","}' $W/groups.tsv)
  C="scripts/candidate_run.py --transport $T $X --groups $G --skip $SKIP --groups-file $W/groups.tsv --src $S --faults /tmp/efs-stage2-faults --sha $SHA --dir $R"
  would=$(cd $S && python3 $C --dry | awk -F'\t' '$2=="run"{printf "%s ", $1}')
  [ "$would" = "$G " ] || { echo "$G SETUP: the driver would run: $would" | tee -a $A/runs.log; continue; }
  echo "$G start $(date '+%F %T') load $(cut -d' ' -f1-3 /proc/loadavg) foreign-efsd $(pgrep -c -x efsd)" >> $A/runs.log
  (cd $S && exec python3 $C) > $A/$G.out 2>&1 &
  d=$!
  python3 $W/portwatch.py $d $A/$G.ports &
  p=$!
  wait $d; rc=$?
  wait $p
  echo "$G end $(date '+%F %T') driver-rc $rc violations $(grep -c VIOLATION $A/$G.ports) disk $(du -sh $R 2>/dev/null | cut -f1)" >> $A/runs.log
  grep -q VIOLATION $A/$G.ports && { echo "$G: port violation, stopping the chain" >> $A/runs.log; break; }
done
echo "chain done $(date '+%F %T')" >> $A/runs.log
