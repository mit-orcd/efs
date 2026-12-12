#!/bin/sh
# Per progress step of a load log that has the store's stderr in it (2>&1): sh split.sh real.log
# Columns are bytes since the previous step, in MB. wal = creates x 536 (derived: a create logs 7 puts,
# 461 B of keys and values, plus 9 B per put and 12 B of record header). fold, small (ranges 0..255)
# and big (256..270) are the logged merge outputs. rest = measured write_bytes minus those four:
# memtable flushes and MANIFEST rewrites. fold_x = fold / rest, about how often a flushed byte is
# rewritten in L0.
awk '
/^kv-compact: start/ { r = $0; sub(/.*range=/, "", r); sub(/ .*/, "", r); fold_line = /l0only=1/; next }
/^kv-compact: end/ { b = $0; sub(/.*bytes=/, "", b); sub(/ .*/, "", b)
    if (fold_line) f += b; else if (r + 0 >= 0 && r + 0 < 256) s += b; else g += b; next }
/^kv-compact: backpressure/ { print "BACKPRESSURE after done=" done; next }
/^PROG/ { for (i = 2; i <= NF; i++) { split($i, a, "="); v[a[1]] = a[2] }
    wal = (v["done"] - done) * 536; done = v["done"]
    rest = v["wr"] - wal - f - s - g
    printf "done=%d t=%s rate=%s n_l0=%s l0_MB=%.0f fds=%s rss_MB=%.0f wr=%.0f wal=%.0f rest=%.0f fold=%.0f small=%.0f big=%.0f fold_x=%.1f\n",
        done, v["t"], v["rate"], v["n_l0"], v["l0_bytes"] / 1e6, v["fds"], v["rss_kb"] / 1024,
        v["wr"] / 1e6, wal / 1e6, rest / 1e6, f / 1e6, s / 1e6, g / 1e6, (rest > 0 ? f / rest : 0)
    f = s = g = 0 }
' "$1"
