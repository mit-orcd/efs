#!/bin/sh
# D178 plan: bare metadata store at 10^6 and 10^7 files, by real creates and bulk-built. From the root of a source
# tree, after make efs-kv-bench: sh scripts/evidence/d178/fill_bare.sh STOREDIR  (a new directory on a data drive)
set -u
S=$1
for n in 1M 10M; do for m in real bulk; do
    d=$S/$m-$n/kv; mkdir -p "$(dirname "$d")"; t0=$(date +%s)
    ./efs-kv-bench --path "$d" --mode $m --add-entries $n --export "$d.x" > "$S/$m-$n.log" 2>&1
    echo "$m $n rc=$? wall_s=$(($(date +%s) - t0))"
    grep -h '^PHASE\|^EXPORT\|^BYTES\|^DONE' "$S/$m-$n.log"
    du -sb "$d"
    rm -f "$d.x.g0" "$d.x.g2"
done; done
