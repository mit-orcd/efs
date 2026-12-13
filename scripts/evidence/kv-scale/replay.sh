#!/bin/sh
# K360 step 1: reopen time after SIGKILL and identical exports, old binary against new: sh replay.sh OLD NEW WORKDIR
# Per memtable (64 MiB, 4 MiB) and order: fresh 10M bulk base, three reopens with an empty WAL, creates until the
# WAL reaches a size near a full memtable, kill -9, three reopens per binary on copies, then one export per binary.
set -u
ulimit -n "$(ulimit -Hn)"
old=$1; new=$2; mkdir -p "$3" && cd "$3" || exit 1
drop() { "$HOME/bin/edelete" --force --delete "$PWD/$1" >/dev/null 2>&1; rm -f $1.state $1.kvlog; }
cp2() { drop $1; cp -a s $1; cp s.state $1.state; }
open3() { for n in 1 2 3; do cp2 c; "$1" --path "$PWD/c" $2 --read-random-entries 1 >open.log 2>&1; grep -h '^OPEN\|FAIL' open.log | sed "s|^|$3 |"; done; }
for arm in "mem64 --memtable 64M 100000000" "mem4 --memtable 4M 6000000"; do
    set -- $arm; name=$1
    f="$2 $3"; min=$4
    for o in random load; do
        drop s
        "$new" --path "$PWD/s" --mode bulk --big-dirs 4 --add-entries 10000000 >base.log 2>&1 || { echo FAIL base; exit 1; }
        echo "== $name $o empty-WAL"; open3 "$old" "$f" old; 
        "$new" --path "$PWD/s" $f --order $o --add-entries 100000000 >kill.log 2>&1 & pid=$!
        sleep 3; i=0
        while :; do w=$(stat -c %s s/wal 2>/dev/null || echo 0); [ $w -ge $min ] && break; i=$((i+1)); [ $i -gt 6000 ] && break; kill -0 $pid 2>/dev/null || break; sleep 0.01; done
        kill -9 $pid || echo "FAIL kill"; wait $pid 2>/dev/null
        echo "== $name $o wal=$(stat -c %s s/wal)"
        open3 "$old" "$f" old
        open3 "$new" "$f" new
        cp2 co; cp2 cn
        "$old" --path "$PWD/co" $f --export eo >eo.log 2>&1 || { echo FAIL export old; tail -3 eo.log; }
        "$new" --path "$PWD/cn" $f --export en >en.log 2>&1 || { echo FAIL export new; tail -3 en.log; }
        grep -h ^EXPORT eo.log en.log | cut -c1-120
        if cmp eo.g0 en.g0 && cmp eo.g2 en.g2; then echo "SAME export $name $o"; else echo "DIFFER export $name $o"; fi
    done
done
drop s; drop c; drop co; drop cn; rm -f eo.g* en.g*
echo DONE replay
