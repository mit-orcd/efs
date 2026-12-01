#!/bin/sh
# sh run_leader.sh <built tree> <out dir> <runs> [first run]
# K220: leader_write.py, cells stop/kill x non-root/uid 0, in turn, <runs> times each. uid 0 runs the whole harness
# under `unshare -Urm --propagation slave`. Logs, calls.bin and result.json stay in <out>/<fault>-<writer>-<run>/; the stores go with
# EFS_RUN_RM (ORCD hosts: "$HOME/bin/edelete --force --delete"). EFS_EVIDENCE_PORTS=lo-hi is required.
# EFS_K220_WHO=nonroot leaves the uid 0 cells out (a host that refuses unprivileged user namespaces).
here=$(dirname "$0")
tree=$1 out=$2 runs=$3 n=${4:-1}
mkdir -p "$out/tmp"
while [ "$n" -le "$runs" ]; do
  for fault in stop kill; do
    for who in ${EFS_K220_WHO:-nonroot root}; do
      ns=
      [ "$who" = root ] && ns="unshare -Urm --propagation slave"
      d="$out/$fault-$who-$n"
      said=$(TMPDIR="$out/tmp" timeout -k 30 420 $ns python3 -u "$here/leader_write.py" "$tree" "$fault" "$d" < /dev/null 2>&1)
      rc=$?
      echo "RUN $fault-$who-$n rc=$rc $(printf '%s\n' "$said" | tail -1)"
      [ "$rc" = 0 ] || printf '%s\n' "$said" | tail -20
      for w in "$out"/tmp/efs-k220-*; do
        [ -d "$w" ] || continue
        if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"
        elif [ "$rc" = 0 ]; then ${EFS_RUN_RM:-rm -rf} "$w" > /dev/null
        else mv "$w" "$d/stores"; echo "stores kept in $d/stores"; fi
      done
    done
  done
  n=$((n + 1))
done
echo ALL-DONE
