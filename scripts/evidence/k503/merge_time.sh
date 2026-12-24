#!/bin/sh
# usage: merge_time.sh FIXDIR BASEDIR WORK  (two built trees; WORK new, on a data volume, host held alone).
set -e
fix=$(cd "$1" && pwd) base=$(cd "$2" && pwd) src=$(cd "$(dirname "$0")" && pwd)/merge_time.c
mkdir "$3"
w=$(cd "$3" && pwd)
for t in fix base; do
    eval tree=\$$t
    gcc -O2 -D_GNU_SOURCE -I"$tree/include" -o "$w/$t.bin" "$src" "$tree/libefs.a" -lpthread -lm -ldl
done
for round in 1 2 3 4 5; do
    for shape in "400 4 0" "32 16 1"; do
        for t in base fix; do
            mkdir "$w/run"
            echo "$t round=$round $("$w/$t.bin" "$w/run" $shape | grep ^TIME)"
            rm -rf "$w/run"
        done
    done
done
