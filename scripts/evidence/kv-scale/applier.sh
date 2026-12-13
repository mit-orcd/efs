#!/bin/sh
# K369 3a, the file system calls of the applier thread: sh applier.sh BINDIR RUNDIR
# Per key order: a fresh 6M bulk base, then 30 s of the efsd model (4 MiB memtable, a snapshot pin every 5,000
# creates) under strace -ff; the applier's own trace file is counted by call and by the file it names.
set -u
b=$1; r=$2
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
for o in random load interleaved=16 interleaved=256; do
    "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog tr.*
    "$t" --path "$r/s" --mode bulk --big-dirs 4 --add-entries 6000000 >base.log 2>&1 || { echo FAIL base; exit 1; }
    strace -ff -y -qq -o tr \
        -e trace=openat,write,pwrite64,fsync,fdatasync,ftruncate,fallocate,rename,renameat,renameat2,unlink,unlinkat,close \
        "$t" --path "$r/s" --memtable 4M --order "$o" --seconds 30 --apply-rate max --export-every 5000 \
        --model efsd >model.log 2>&1 || echo "FAIL model $o"
    tid=$(grep -o 'applier_tid=[0-9]*' model.log | cut -d= -f2)
    echo "== $o $(grep -h '^MHOLD' model.log)"
    [ -s "tr.$tid" ] || { echo FAIL no applier trace; continue; }
    # call name and the file, numbers folded, calls on non-files left out
    sed -n 's/^\([a-z0-9_]*\)(\(.*\)$/\1 \2/p' "tr.$tid" | grep "$r/s" |
        awk -v s="$r/s" '{ i = index($0, s); f = substr($0, i + length(s)); sub(/[>",)].*/, "", f); gsub(/[0-9]+/, "N", f); print "CALL", $1, f }' |
        sort | uniq -c | sort -rn
    # the 20-byte file header each WAL switch writes into the reserved next file
    echo "HEADERS $(grep -cE '^pwrite64\(.*/wal\.[0-9]+>.*, 20, 0\)' "tr.$tid")"
    echo "CALLS_END $o"
done
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog tr.*
echo "DONE applier"
