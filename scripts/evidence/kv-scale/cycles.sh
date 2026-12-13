#!/bin/sh
# K360 question 1, L1 bytes per L1 cycle under the best settings arm: sh cycles.sh BINDIR RUNDIR [FILES BIGDIRS MORE]
# Memtable 64 MiB, trigger 1000 files, L0 cap 4 GB, random order. Every 5 s the creates done and the size of the
# merge log are sampled, so each merge line in s.kvlog can be placed at a create count (cycles.py).
set -u
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}; more=${5:-50000000}
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog samples
"$t" --path "$r/s" --mode bulk --big-dirs "$big" --add-entries "$files" >base.log 2>&1 || { echo FAIL base; exit 1; }
"$t" --path "$r/s" --memtable 64M --l0-max 1000 --l0-bytes 4B --order random --add-entries "$more" >run.log 2>&1 &
pid=$!
while kill -0 "$pid" 2>/dev/null; do
    done_=$(grep '^PROG' run.log | tail -n 1 | sed 's/.*done=\([0-9]*\).*/\1/')
    echo "${done_:-0} $(stat -c %s s.kvlog 2>/dev/null || echo 0)" >>samples
    sleep 5
done
wait "$pid" || echo "FAIL run"
grep -h '^PHASE\|^BYTES' run.log
python3 "$here/cycles.py" s.kvlog samples
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state
echo "DONE cycles"
