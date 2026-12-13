#!/bin/sh
# K360 candidates from the store's own settings (no code change): sh policies.sh BINDIR RUNDIR [FILES BIGDIRS MORE]
# Per policy and order: a fresh bulk-built store, MORE creates, then point reads with the same settings.
# ONLY="name ..." picks policies and ORDERS="random" orders. A bulk base starts with an empty L0: MORE must be
# several L0 caps (about 200 bytes per create) for the L1 figures to be steady-state ones.
# K, M and B are decimal (64M = 64,000,000 bytes).
set -u
b=$1; r=$2; files=${3:-100000000}; big=${4:-4}; more=${5:-10000000}
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
t=$b/efs-kv-bench
for policy in "default:" "files1000:--l0-max 1000" "files4000:--l0-max 4000" "mem64:--memtable 64M" \
    "mem64files1000:--memtable 64M --l0-max 1000" "mem64files1000cap4G:--memtable 64M --l0-max 1000 --l0-bytes 4B"; do
    name=${policy%%:*}; flags=${policy#*:}
    case " ${ONLY:-$name} " in *" $name "*) ;; *) continue ;; esac
    for o in ${ORDERS:-random load}; do
        echo "== $name $o $(date +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
        "$t" --path "$r/s" --mode bulk --big-dirs "$big" --add-entries "$files" >"base.log" 2>&1 || { echo FAIL base; exit 1; }
        # word splitting of $flags is intended
        "$t" --path "$r/s" $flags --order "$o" --add-entries "$more" --read-random-entries 200000 >"$name-$o.log" 2>&1 ||
            echo "FAIL $name $o"
        grep -h '^PHASE\|^BYTES' "$name-$o.log"
        grep -h '^PROG' "$name-$o.log" | tail -n 1 | grep -o 'n_l0=.*'
        "$HOME/bin/edelete" --force --delete "$r/s" >/dev/null 2>&1; rm -f "$r/s.state" "$r/s.kvlog"
    done
done
echo "DONE policies"
