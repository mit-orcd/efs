#!/bin/sh
# dircount.sh RUN STORE_COUNT: per store root on this member, files, fragments over 4 KiB, directories.
# Run on each member host (for example with ssh) after a fill and after the drain; the directory delta is the
# per-file directory cost reported in the K355 page. Usage: sh dircount.sh r2fix-dir4-s4-d4-015742 4
RUN=$1; N=$2
for i in $(seq 1 "$N"); do
  d=/data1/$(printf %02d "$i")/k355-$RUN
  [ -d "$d" ] || continue
  echo "$d files=$(find "$d" -type f | wc -l) frag4k=$(find "$d/data" -type f -size +4k 2>/dev/null | wc -l) dirs=$(find "$d" -type d | wc -l)"
done
