#!/bin/sh
# Build the KV-scale tools from a source tree (git archive): sh scripts/evidence/kv-scale/build.sh OUTDIR
# libefs.a carries the project's CFLAGS (-O3 -g -fno-omit-frame-pointer), so perf record -g works.
set -eu
out=$1
mkdir -p "$out"
make -j "$(nproc)" libefs.a
for t in load bench; do
    [ -f "src/bench/kv_scale_$t.c" ] || continue
    gcc -O3 -g -fno-omit-frame-pointer -march=native -D_GNU_SOURCE -Iinclude -Ideps/blake3 -Isrc/common -Isrc/meta/meta_apply \
        -Wall -o "$out/kv_scale_$t" "src/bench/kv_scale_$t.c" libefs.a -lpthread -lm -ldl -libverbs
done
