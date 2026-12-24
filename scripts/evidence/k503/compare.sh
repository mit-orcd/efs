#!/bin/sh
# K503: run the fix's two tests against the fix's and the base's sources: peak bytes, and what each writes.
# usage: compare.sh FIXDIR BASEDIR  (two trees on a Linux host's data volume, neither built yet)
#   git archive FIX | tar xf - -C FIXDIR
#   git archive BASE | tar xf - -C BASEDIR
#   git archive FIX Makefile tests/test_k503_merge.c tests/test_k503_export_memory.c | tar xf - -C BASEDIR
# Measured with FIX b7b1737fc and BASE abca27290.
# Each half's lines start with its tree (head, base), so a count can tell a missing half from a doubled one.
set -e
fix=$(cd "$1" && pwd) base=$(cd "$2" && pwd)
for t in "$fix" "$base"; do
    cd "$t"
    mkdir tmp out
    make -j16 tests/test_k503_export_memory tests/test_k503_merge >make.log 2>&1
    TMPDIR=$PWD/tmp ./tests/test_k503_merge "$PWD/out" >merge.log 2>&1
    (cd out && find . -type f \( -name 'image-*' -o -name 'seg-*' \) | sort | xargs sha256sum) >outputs.sha
done
cmp "$fix/outputs.sha" "$base/outputs.sha" && echo SAME-BYTES
cd "$fix" && TMPDIR=$PWD/tmp ./tests/test_k503_export_memory | grep '^k503' | sed 's/^/head /'
# base: the export stops the test first (the refusal cells and its bound), so they are cut for the compaction figure
cd "$base"
sed -i -e "/^    export_refused(dir, /d" -e "/FAIL: the export.s memory/{n;d}" tests/test_k503_export_memory.c
make tests/test_k503_export_memory >make2.log 2>&1
TMPDIR=$PWD/tmp ./tests/test_k503_export_memory | grep '^k503' | sed 's/^/base /' || true
