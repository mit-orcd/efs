#!/bin/sh
# K360 question 4, point and listing latency with about 20 L0 files per range: sh reads.sh BINDIR RUNDIR [FILES BIGDIRS]
# Arms are name:MORE:flags. base4 and base64 fold at 4 files; l14 and l20 never fold (L0 cap 4 GB), so one file per
# range stays per flush (about 115,000 random creates). Per arm: fresh bulk base, MORE random creates, then the efsd
# model's 16 readers (lookup, getattr, whole-directory readdir, and a lookup of a missing name) idle, under 5,000
# creates/s and at full create rate, then a create-only run. Bloom filters build in the background after open: for
# figures with every filter in place, build a scratch copy that sleeps before the model's clock starts.
# ARMS in the environment replaces the list.
set -u
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}
nofold="--memtable 64M --l0-max 100000 --l0-bytes 4B"
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
arms=${ARMS:-"base4:3000000:--memtable 4M;base64:3000000:--memtable 64M;l14:1600000:$nofold;l20:2300000:$nofold"}
IFS=';'
for arm in $arms; do
    unset IFS
    name=${arm%%:*}; rest=${arm#*:}; more=${rest%%:*}; flags=${rest#*:}
    "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
    "$t" --path "$r/s" --mode bulk --big-dirs "$big" --add-entries "$files" >base.log 2>&1 || { echo FAIL base; exit 1; }
    # word splitting of $flags is intended
    "$t" --path "$r/s" $flags --order random --add-entries "$more" >add.log 2>&1 || echo "FAIL add $name"
    echo "== $name after adds $(grep '^PROG' add.log | tail -n 1 | grep -o 'n_l0=.*')"
    for rate in 0 5000 max; do
        echo "== $name creates=$rate $(date +%T)"
        "$t" --path "$r/s" $flags --order random --seconds 30 --apply-rate "$rate" --export-every 0 --model efsd \
            >model.log 2>&1 || echo "FAIL model $name $rate"
        grep -h '^MODEL\|^MREAD\|^WRITES' model.log
    done
    echo "== $name create-only $(date +%T)"
    "$t" --path "$r/s" $flags --order random --add-entries 1000000 >add.log 2>&1 || echo "FAIL add2 $name"
    grep -h '^PHASE' add.log
    echo "n_l0 and fds: $(grep '^PROG' add.log | tail -n 1 | grep -o 'n_l0=.*')"
done
"$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f s.state s.kvlog
echo "DONE reads"
