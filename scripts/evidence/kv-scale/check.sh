#!/bin/sh
# efs-kv-bench against itself and the loader: sh check.sh BINDIR WORKDIR FILES BIGDIRS
# Same rows means identical exports of both groups. WORKDIR must not exist.
set -u
b=$1; w=$2; n=$3; big=$4
mkdir "$w" && cd "$w" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
fail=0
same() { if cmp -s "$1.g0" "$2.g0" && cmp -s "$1.g2" "$2.g2"; then echo "SAME $1 $2"; else echo "DIFFER $1 $2"; fail=1; fi; }
run() { name=$1; shift; "$t" "$@" >"$name.out" 2>&1 || { echo "FAIL $name"; tail -n 5 "$name.out"; fail=1; }; grep -h '^PHASE\|^BYTES\|^KV\|^EXPORT' "$name.out"; }
run loader load real loader "$n" "$big"
run loader-x load export loader l
run one --path one --big-dirs "$big" --add-entries "$n" --export a1
same l a1
run many --path many --big-dirs "$big" --threads 16 --add-entries "$n" --export a16
same a1 a16
run bulk --path bulk --big-dirs "$big" --mode bulk --add-entries "$n" --export ab
same a1 ab
q=$((n / 10))
run edit1 --path one --seed 7 --edit-random-entries "$q" --delete-random-entries "$q" --read-random-entries "$q" --export e1
run edit16 --path many --seed 7 --threads 16 --edit-random-entries "$q" --delete-random-entries "$q" --read-random-entries "$q" --export e16
same e1 e16
run more --path one --threads 4 --add-entries "$q" --read-random-entries "$q"
run raw --path raw --raw --threads 8 --add-entries "$n" --read-random-entries "$q" --edit-random-entries "$q" --delete-random-entries "$q"
run ops --path bulk --ops lookup,create,unlink,rename
grep -h '^OP' ops.out | cut -c1-120
[ "$fail" = 0 ] && echo "DONE check PASS" || echo "DONE check FAIL"
