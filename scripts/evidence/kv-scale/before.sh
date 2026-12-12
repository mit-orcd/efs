#!/bin/sh
# K360 before-figures (also the after-run): sh before.sh BINDIR RUNDIR [FILES BIGDIRS MORE]
# Each order starts from its own freshly bulk-built store of FILES (100M) and creates MORE (10M) files,
# with one profile window at half way. Then the NOSYNC control, two batch sizes, the KV calls per
# create, and last the whole load through the apply path, profiled at 8, 25, 50 and 95 %.
set -u
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}; more=${5:-10000000}
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
stamp() { echo "== $1 $(date +%T) load=$(cut -d' ' -f1-3 /proc/loadavg) fuse=$(ps -C efs-fuse -o time= | tr -d ' ') free=$(df -B1G --output=avail . | tail -n 1 | tr -d ' ')G"; }
gone() { "$HOME/bin/edelete" --force --delete "$r/$1" >/dev/null 2>&1; rm -f "$r/$1.state" "$r/$1.kvlog"; }
# one NAME AT OUT ARGS...: run the tool on store NAME, sample when AT creates are done
one() {
    name=$1; at=$2; out=$3; shift 3
    "$t" --path "$r/$name" "$@" >"$out.log" 2>&1 &
    p=$!
    [ "$at" = 0 ] || sh "$b/sample.sh" "$p" "$out.log" "$at" "$r/$out.sample"
    wait "$p" || echo "FAIL $out"
    grep -h '^PHASE\|^BYTES\|^KV' "$out.log"
}
for o in load interleaved=16 interleaved=256 random; do
    stamp "$o"
    one s 0 "base-$o" --mode bulk --big-dirs "$big" --add-entries "$files"
    one s $((more / 2)) "$o" --order "$o" --add-entries "$more"
    gone s
done
for o in load random; do
    stamp "nosync $o"
    one s 0 "base-nosync-$o" --mode bulk --big-dirs "$big" --add-entries "$files"
    one s 0 "nosync-$o" --nosync --order "$o" --add-entries "$more"
    gone s
done
stamp "batch 256 random"
one s 0 base-b256 --mode bulk --big-dirs "$big" --add-entries "$files"
one s 0 batch256 --apply-batch 256 --order random --add-entries "$more"
gone s
stamp counts
one s 0 base-counts --mode bulk --big-dirs "$big" --add-entries "$files"
"$t" --path "$r/s" --ops create >counts.log 2>&1; grep -h '^COUNT\|^OP' counts.log
gone s
stamp load-from-empty
"$t" --path "$r/real" --big-dirs "$big" --add-entries "$files" >real.log 2>&1 &
p=$!
for pc in 8 25 50 95; do sh "$b/sample.sh" "$p" real.log $((files / 100 * pc)) "$r/real-at$pc" || break; done
wait "$p" || echo "FAIL load"
grep -h '^PHASE\|^BYTES\|^KV' real.log
stamp end
echo "DONE before"
