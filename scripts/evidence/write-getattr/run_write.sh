#!/bin/sh
# sh run_write.sh <before tree> <after tree> <out dir> <rate|count> <rounds>
# One write_rate.py run per build, writer (nonroot: as the caller; root: uid 0 under `unshare -Urm`) and round; the
# build order alternates by round. EFS_EVIDENCE_PORTS=lo-hi is required. Stores go with EFS_RUN_RM (ORCD hosts:
# "$HOME/bin/edelete --force --delete"), and stay when a run failed.
# K220, members on another host: EFS_WR_BEFORE_AT and EFS_WR_AFTER_AT name each build's member 1 (address:port, a
# cluster of scripts/evidence/k220/net_members.py); see write_rate.py for the other settings.
here=$(cd "$(dirname "$0")" && pwd)
before=$1 after=$2 out=$3 mode=$4 rounds=$5
mkdir -p "$out/tmp"
n=1
while [ "$n" -le "$rounds" ]; do
  order="before after"
  [ $((n % 2)) = 0 ] && order="after before"
  for b in $order; do
    tree=$before at=${EFS_WR_BEFORE_AT-}
    [ "$b" = after ] && tree=$after at=${EFS_WR_AFTER_AT-}
    for who in nonroot root; do
      ns=
      [ "$who" = root ] && ns="unshare -Urm"
      tag=$mode-$b-$who-$n
      EFS_WR_REMOTE=$at TMPDIR="$out/tmp" timeout -k 30 900 $ns python3 -u "$here/write_rate.py" "$tree" "$out/$tag.json" "$mode" \
        < /dev/null > "$out/$tag.out" 2>&1
      rc=$?
      echo "RUN $tag rc=$rc $(tail -1 "$out/$tag.out" | cut -c1-300)"
      for w in "$out"/tmp/efs-wr-*; do
        [ -d "$w" ] || continue
        if grep -q " $w/" /proc/mounts; then echo "MOUNT LEFT $w"
        elif [ $rc != 0 ]; then mv "$w" "$out/$tag.stores"; echo "STORES KEPT $out/$tag.stores"
        else ${EFS_RUN_RM:-rm -rf} "$w" > /dev/null; fi
      done
    done
  done
  n=$((n + 1))
done
echo ALL-DONE
