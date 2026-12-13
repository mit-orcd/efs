#!/bin/sh
# K369: each build refuses the other's store and leaves it unchanged: sh refuse.sh RUNDIR OLDBINDIR NEWBINDIR
R=$1; OLD=$2/efs-kv-bench; NEW=$3/efs-kv-bench
mkdir -p $R; cd $R || exit 1
state() { (cd "$1" && find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16); }
for w in OLD NEW; do
    eval t=\$$w; [ $w = OLD ] && o=$NEW || o=$OLD
    "$HOME/bin/edelete" --force --delete "$R/$w" >/dev/null 2>&1; rm -f $w.state $w.kvlog
    "$t" --path "$R/$w" --mode bulk --big-dirs 0 --add-entries 2000000 >$w.base.log 2>&1 || echo FAIL base $w
    "$t" --path "$R/$w" --add-entries 50000 >$w.add.log 2>&1 || echo FAIL add $w
    before=$(state $R/$w); echo "$w store: $(head -1 $R/$w/MANIFEST) wal=$(cd $R/$w && echo wal*)"
    "$o" --path "$R/$w" --read-random-entries 1 >$w.other.log 2>&1; rc=$?
    echo "$w store opened by the other build: rc=$rc unchanged=$([ "$before" = "$(state $R/$w)" ] && echo yes || echo NO)"
    grep -ihE 'refus|unsupported|fail|OPEN' $w.other.log | head -4; tail -3 $R/$w.kvlog 2>/dev/null
    "$t" --path "$R/$w" --read-random-entries 1 >$w.own.log 2>&1; echo "$w store reopened by its own build: rc=$?"
    "$HOME/bin/edelete" --force --delete "$R/$w" >/dev/null 2>&1; rm -f $w.state $w.kvlog
done
