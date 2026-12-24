#!/bin/bash
# 1.0.1 gate parts 8 and 9 with three servers on three hosts and the mount on a fourth; run from the Mac.
#   gate.sh 8|9 COMMIT        8: the refusals (1.0 against COMMIT both ways, and a 1.0 server among new ones)
#                                and the 1.0 stores (a fresh copy) open under COMMIT
#                             9: COMMIT takes over 1.0's stores after a clean stop and after kill -9 with the fence
#   env: CELL_MOUNT (fcstor006), CELL_SERVERS ("fcstor008 fcstor009 fcstor011"), CELL_SLOT (13, a data slot this run may
#        use on all four hosts), CELL_TRANSPORT=tcp|rdma (rdma only with CELL_RDMA_OK=1, on Mike's word),
#        CELL_OLD_TREE (built 1.0 tree on the shared disk), CELL_NET_DEV (the server hosts' device for that transport),
#        CELL_DRY=1: print the plan and stop; no host is touched
# GATE_RELEASE as in gate101/common.sh: unset marks the RESULT line TRIAL; set, COMMIT must be it.
# It starts and returns, so exit 0 means STARTED, not passed; the result is the one line "RESULT p8|p8b COMMIT passed|failed" in result.txt, whose path it prints.
# Limits: written for the fcstor layout (/data1/NN slots, mounts under /tmp/efs/mounts, ens10f0np0 and ibs1f0); parts 8
# and 9 use the same ports, so do not run both on the same hosts at once. The 1.0 tree default is a kept build: do not remove it.
# Steps and checks are cell.py's; each ends "STEP name PASS|FAIL".
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# the repository: CELL_REPO, else where this file is, else the current directory (p8.sh runs an extracted copy)
repo=${CELL_REPO:-$here}; git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 || repo=$PWD
coord=$(cd "$repo" && cd "$(git rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts
O=$coord/orcd
part=${1:?usage: gate.sh 8|9 COMMIT}; full=$(git -C "$repo" rev-parse --verify "${2:?usage: gate.sh 8|9 COMMIT}^{commit}")
c=${full:0:12}
trial=" TRIAL, rows not checked"
if [ -n "${GATE_RELEASE:-}" ]; then
  [ "$(git -C "$repo" rev-parse --verify "$GATE_RELEASE^{commit}")" = "$full" ] || { echo "gate.sh: COMMIT $full is not GATE_RELEASE $GATE_RELEASE" >&2; exit 2; }
  python3 "$here/../gate101/check_rows.py" --release "$GATE_RELEASE" --repo "$repo" || { echo "gate.sh: part 7 rows are not ready for $GATE_RELEASE" >&2; exit 2; }
  trial=""
fi
: "${CLAUDE_CODE_HOST_SESSION_ID:?the session id, for checkout.sh}"
mnt=${CELL_MOUNT:-fcstor006}; read -r -a srv <<<"${CELL_SERVERS:-fcstor008 fcstor009 fcstor011}"
slot=${CELL_SLOT:-13}; tr=${CELL_TRANSPORT:-tcp}
[ ${#srv[@]} = 3 ] || { echo "gate.sh: three server hosts" >&2; exit 2; }
case "$part" in
  8) steps='populate|copy ra|copy rb|copy rc|copy al|copy dn|refuse ra new old|refuse rb old new|joiner rc|alone al|dnew dn';;
  9) steps='populate|copy dn|copy kl|dnew dn|kill9 kl';;
  *) echo "gate.sh: part 8 or 9" >&2; exit 2;;
esac
case "$tr" in
  tcp) dev=${CELL_NET_DEV:-ens10f0np0};;
  rdma) [ "${CELL_RDMA_OK:-}" = 1 ] || { echo "gate.sh: an RDMA run needs Mike's word (CELL_RDMA_OK=1)" >&2; exit 2; }; dev=${CELL_NET_DEV:-ibs1f0};;
  *) echo "gate.sh: tcp or rdma" >&2; exit 2;;
esac
name=$part; [ "$part" != 9 ] || name=8b   # the gate table calls the take-over 8b; its part 9 is K475's cell
if [ -n "${CELL_DRY:-}" ]; then
  echo "dry: part $name, commit $c$trial, $tr on $dev, servers ${srv[*]}, mount $mnt, slot $slot, steps $steps"
  exit 0
fi
bash "$coord/send-src.sh" "$full"
for h in "$mnt" "${srv[@]}"; do    # the holds first: nothing touches a host before all four are granted
  bash "$coord/checkout.sh" "$CLAUDE_CODE_HOST_SESSION_ID" "gate101 p$part" "1.0/1.0.1 on separate hosts, $tr, $c" "$h" cluster >/dev/null
done
run="g101p$part-${c:0:8}-$(date +%H%M%S)"
D="/home/erbmi1/orcd/scratch/efs/gate101/$c/p$part/$run"
addrs=$(for h in "${srv[@]}"; do "$O" "$h" "ip -4 -o addr show dev $dev | awk '{split(\$4,a,\"/\"); print a[1]; exit}'"; done | paste -sd, -)
[ "$(tr ',' '\n' <<<"$addrs" | grep -c .)" = 3 ] || { echo "gate.sh: no address on $dev on every server host: $addrs" >&2; exit 2; }
old=${CELL_OLD_TREE:-/home/erbmi1/orcd/scratch/efs/d6c2a095ec2a-a5dcbd9c}
env="export CELL_NEW=$c CELL_SUF=$run CELL_W=$D/cells CELL_RUN=/data1/$slot/$run CELL_MNT=/tmp/efs/mounts/$run CELL_RPC=$D/rpc CELL_OLD_TREE=$old CELL_TRANSPORT=$tr CELL_HOSTS=$(IFS=,; echo "${srv[*]}") CELL_ADDRS=$addrs"
"$O" "$mnt" "set -e; mkdir -p -m 700 $D $D/rpc; mkdir -p $D/cells $D/rpc/0 $D/rpc/1 $D/rpc/2; cat > $D/cell.py" < "$here/cell.py"
# its three binaries against the sha256 written in run.sh below (read Dec 24 on fcstor006 from that tree)
# the kept 1.0 tree is checked against the released one, file by file, before any step (run.sh below)
git -C "$repo" -c core.quotepath=false ls-tree -r 'v1.0.0-alpha' -- Makefile include src deps tests scripts | "$O" "$mnt" "cat > $D/old-tree.txt"
for i in 0 1 2; do
  "$O" "${srv[$i]}" "$env; screen -dmS $run-agent$i bash -c 'python3 $D/cell.py agent $i > $D/agent$i.log 2>&1'"
done
"$O" "$mnt" "cat > $D/run.sh" <<EOF2
#!/bin/bash
$env
result() { echo "RESULT p$name $c \$1$trial (rc \$2, \$(date +%H:%M)) log $D" | tee -a $D/result.txt; touch $D/rpc/done; }
T=\$HOME/orcd/scratch/efs/$c-$run
(
  echo "gate101 p$name tests commit $c (\$(date +%H:%M)) host $mnt servers ${srv[*]} ($addrs) $tr, 1.0 tree $old"
  [ -x $old/efsd ] && [ -x $old/efs-fuse ] || exit 3
  printf '%s  %s\n' 1f5d86486f2320767ec73b8d916ebbc9c9e02f731165b7c57061e74417faaf2c efsd 457cc753ff41db46e01247e215b7c012aa60046573db0e7091c3f5472063d758 efs-fuse 8a8b814e4951f62e778008a1deff73033a8e08e5d8f58ee674cc9766ebd73fa3 efs-mgmt | (cd $old && sha256sum --strict -c -) || exit 1
  mkdir -p \$T && git -C \$HOME/orcd/scratch/efs/efs-src.git archive $full Makefile include src deps scripts | tar -x -C \$T \\
    && bash \$T/scripts/evidence/gate101/gate_hooks.sh tree $old < $D/old-tree.txt || exit 1
  (cd \$T && make -j16 EFS_GIT_ID=$c EFS_GIT_DESCRIBE=$c EFS_GIT_BRANCH=gate101 efsd efs-fuse efs-mgmt > $D/build.log 2>&1) \\
    && sha256sum $old/efsd $old/efs-fuse \$T/efsd \$T/efs-fuse \\
    && C=d6c2a095ec2a GATE_RELEASE=${GATE_RELEASE:-} bash \$T/scripts/evidence/gate101/gate_hooks.sh plain $old/efsd $old/efs-fuse \\
    && C=$c GATE_RELEASE=${GATE_RELEASE:-} bash \$T/scripts/evidence/gate101/gate_hooks.sh plain \$T/efsd \$T/efs-fuse || exit 1
  S='$steps'; IFS='|'; for s in \$S; do IFS=' '
    echo "== \$s"
    python3 -u $D/cell.py \$s > $D/step.log 2>&1; rc=\$?; cat $D/step.log
    grep -q "STEP \${s%% *} PASS\$" $D/step.log && [ \$rc = 0 ] || exit 1
  done
) > $D/log.txt 2>&1
rc=\$?
echo "COUNT p$name: steps asked $(tr '|' '\n' <<<"$steps" | grep -c .), passed \$(grep -c 'STEP .* PASS\$' $D/log.txt)" >> $D/log.txt
case \$rc in 0) result passed 0;; 3) result "NOTRUN no built 1.0 tree at $old" 3;; *) result failed \$rc;; esac
EOF2
"$O" "$mnt" "screen -dmS $run bash $D/run.sh"
echo "started $run on $mnt; result: $mnt:$D/result.txt, log: $D/log.txt"
