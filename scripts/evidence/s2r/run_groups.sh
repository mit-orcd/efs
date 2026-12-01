#!/bin/bash
# Stage 2 readiness runs on one ORCD host: one candidate_run.py attempt per group, in order. Run in screen after build.sh.
# Usage: run_groups.sh SHA9 GROUP... Nothing is qualified. Environment: RDMA_DEV, RDMA_IP (rdma groups).
# The groups file is a private copy of the candidate tree's, with only port options added (diff saved beside the logs).
# Groups with a port option are confined to 19300-19399; the others listen on ephemeral ports (Q3T, Q3R: one gate has
# no port option) or on their own literal 19500-19699 (OT, OR). portwatch.py stops an attempt on a forbidden listener, and
# for G also on a listener off loopback. G runs only with no efsd or efs-fuse of this user, and with the build values
# exported: its make would otherwise rebuild the tree as "unknown". SANA and SANT are not run by this script. Logs carry the SHA: an attempt at
# another build never overwrites an earlier one. Hh and Hi get the OpenMPI IOR of build_ior.sh if the tree passes none.
set -u
SHA=$1; shift
W=/tmp/efs-stage2-work D=/tmp/efs-stage2-work/fuse S=/tmp/efs-stage2-src
A=$HOME/efs-artifacts/stage2-followup-20261130/$(hostname -s)
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
mkdir -p $A /tmp/efs-stage2-run
# bind(0) must never be able to pick 17430-17435 or 27432/27433
awk '$1 <= 27433 {exit 1}' /proc/sys/net/ipv4/ip_local_port_range || { echo "SETUP: ephemeral port range reaches the forbidden ports" | tee -a $A/runs.log; exit 1; }
{ echo "== ss -lntu before $* ($(date '+%F %T'))"; ss -lntu; echo "== range $(cat /proc/sys/net/ipv4/ip_local_port_range)"; } | tee -a $A/runs.log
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
    elif g in ('Q3T', 'Q3R'):
        new = line.replace(' --candidate ', f' {q} --fixture soak_port_base=19380 --fixture ao_base_port=19390 --candidate ')
    elif g in ('Hh', 'Hi') and ' --ior ' not in line:
        new = line.replace(' --work ', ' --ior $HOME/efs-tools/ior-4.0.0-ompi/bin/ior --work ')
    elif g in ('SK', 'SR'):
        new = line.replace(' --source {SHA}', ' --port-base 19300 --source {SHA}')
    changed = g in ('K125', 'K111', 'Q3T', 'Q3R', 'Q6T', 'Q6R', 'Q9T', 'Q9R', 'SK', 'SR') or g in ('Hh', 'Hi') and ' --ior ' not in line
    assert (new != line) == changed, g
    out.append(new)
open(dst, 'w').write('\n'.join(out))
EOF
diff $S/scripts/candidate_groups.tsv $W/groups.tsv > $A/groups.tsv.diff
for G in "$@"; do
  X= T=tcp CONF=confined
  unset EFS_GIT_ID EFS_GIT_DESCRIBE EFS_GIT_BRANCH
  case $G in
    G) CONF=loopback
       ! pgrep -u $(id -u) -x 'efsd|efs-fuse' >/dev/null || { echo "G SETUP: efsd or efs-fuse already runs" | tee -a $A/runs.log; continue; }
       export EFS_GIT_ID=$SHA EFS_GIT_DESCRIBE=$SHA EFS_GIT_BRANCH=candidate ;;
    DC) X="--copy-to $A/dc-copy" ;;
    K125|K111|Q6T|Q9T|SK) ;;
    Q6R|Q9R|SR) T=rdma ;;
    Ha|Hb|Hc|He|Hd|PN|RH|SC|E3|RN|Hh|Hi|ML|K106|LF|Hg|SIT|OT|Q3T) CONF= ;;
    SIR|OR|Q3R) T=rdma CONF= ;;
    *) echo "$G: not a group this script runs" | tee -a $A/runs.log; continue ;;
  esac
  [ $T = tcp ] || X="--rdma-dev ${RDMA_DEV:?} --rdma-ip ${RDMA_IP:?}"
  export TMPDIR=/tmp/efs-stage2-tmp-$G
  R=/tmp/efs-stage2-run/$G
  mkdir $TMPDIR && [ ! -e $R ] || { echo "$G SETUP: $TMPDIR or $R exists" | tee -a $A/runs.log; continue; }
  # --groups also runs every other group of every row naming $G: skip all others, and check that before starting
  SKIP=$(awk -F'\t' -v g=$G '!/^#/ && NF>1 && $1!="group" && $1!=g {printf "%s%s", s, $1; s=","}' $W/groups.tsv)
  C="scripts/candidate_run.py --transport $T $X --groups $G --skip $SKIP --groups-file $W/groups.tsv --src $S --faults /tmp/efs-stage2-faults --sha $SHA --dir $R"
  would=$(cd $S && python3 $C --dry | awk -F'\t' '$2=="run"{printf "%s ", $1}')
  [ "$would" = "$G " ] || { echo "$G SETUP: the driver would run: $would" | tee -a $A/runs.log; continue; }
  echo "$G start sha $SHA $(date '+%F %T') load $(cut -d' ' -f1-3 /proc/loadavg) foreign-efsd $(pgrep -c -x efsd)" >> $A/runs.log
  (cd $S && exec python3 $C) > $A/$G.$SHA.out 2>&1 &
  d=$!
  python3 $W/portwatch.py $d $A/$G.$SHA.ports $CONF &
  p=$!
  wait $d; rc=$?
  wait $p
  echo "$G end $(date '+%F %T') driver-rc $rc violations $(grep -c VIOLATION $A/$G.$SHA.ports) disk $(du -sh $R 2>/dev/null | cut -f1)" >> $A/runs.log
  grep -q VIOLATION $A/$G.$SHA.ports && { echo "$G: port violation, stopping the chain" >> $A/runs.log; break; }
done
echo "chain done $(date '+%F %T')" >> $A/runs.log
