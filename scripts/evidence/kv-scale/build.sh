#!/bin/sh
# Build efs-kv-bench from a source tree (git archive): sh scripts/evidence/kv-scale/build.sh OUTDIR
# The project's CFLAGS keep frame pointers, so perf record -g works.
set -eu
out=$1
mkdir -p "$out"
make -j "$(nproc)" efs-kv-bench
cp efs-kv-bench "$out/"
