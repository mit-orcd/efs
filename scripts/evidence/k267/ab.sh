#!/bin/bash
# K267: base, item1 and head alternated. usage: ab.sh BASE STORE MNT [ROUNDS]
# BASE/{base,item1,head} are clean trees; STORE a store directory that exists (never tmpfs or NFS);
# MNT a directory for mount points. Plain builds give CPU and rate; one probed run per side gives open misses.
# Env as drive.py (EFS_TRANSPORT, K267_HOST, EFS_EVIDENCE_PORTS). Results in BASE/out.
set -eu
B=$1; S=$2; M=$3; R=${4:-5}
H=$B/head/scripts/evidence/k267
[ -d "$S" ] && [ -w "$S" ] || { echo "store directory $S missing or unwritable" >&2; exit 1; }
mkdir -p "$B/out" "$M"
for t in base item1 head; do
    cp -a "$B/$t" "$B/$t-probe"
    python3 "$H/probe.py" "$B/$t-probe"
    for x in $t $t-probe; do make -C "$B/$x" -j16 all efsd >"$B/out/make-$x.log" 2>&1; done
    (cd "$B/$t" && sha256sum efsd efs-fuse) >"$B/out/sha-$t.txt"
done
one() { # tree label
    { uptime; K267_MOUNTS=$M python3 "$H/drive.py" "$B/$1" "$S/w" || echo FAILED; } >"$B/out/$2.txt" 2>&1
    "$HOME/bin/edelete" --force --delete "$S/w" >/dev/null
    rmdir "$M"/m*
}
for r in $(seq 1 "$R"); do
    order="base item1 head"; [ $((r % 2)) = 0 ] && order="head item1 base"
    for t in $order; do one $t $t-$r; done
done
for t in base item1 head; do one $t-probe probe-$t; done
echo done >"$B/out/done"
