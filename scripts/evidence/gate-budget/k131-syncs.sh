#!/bin/bash
# k131-syncs.sh WORK RUNS: durability calls and Raft entries of the K131 rename driver, per opener set.
# WORK as for cmd-wait.sh (tree/ built, replay.py, nofsync.c, synccount.c, k33-phases.py, cmd-wait.sh).
# rows1: one round, no opener (cluster setup); writer / writer-g: no opener, without / with the second
# replaced name g; one mode: its opener beside that writer; all: the test's configuration.
# WORK/k131-syncs.tsv: cfg run loop_s opens g0 g2 rc wall_s md0_MB then calls and mean us of
# fdatasync raft.log, fdatasync kv/wal, other fdatasync, fsync, syncfs (summed over the processes).
W=$(cd "$1" && pwd) || exit 2
: > "$W/k131-syncs.tsv"
for run in $(seq "$2"); do
    for cfg in rows1 writer writer-g rdonly wronly creat trunc all; do
        rounds=500; readers=0; modes=rdonly
        case $cfg in
            rows1) rounds=1;;
            writer-g) modes=rdonly,wronly,trunc,creat;;
            all) readers=1; modes=rdonly,wronly,trunc,creat;;
            writer) ;;
            *) readers=1; modes=$cfg;;
        esac
        rm -f "$W/wait.tsv"
        bash "$W/cmd-wait.sh" "$W" count 1 env K131_MODES=$modes K131_READERS=$readers K126_ROUNDS=$rounds \
            /usr/bin/python3 -u "$W/k33-phases.py" scripts/evidence/k126/rename_open.py > /dev/null
        /usr/bin/python3 - $cfg $run "$(ls -t "$W"/wait/*.log | head -1)" "$W/wait.tsv" >> "$W/k131-syncs.tsv" <<'PY'
import json, sys
cfg, run, log, tsv = sys.argv[1:]
lines = open(log).read().splitlines()
r = json.loads([l for l in lines if l.startswith('RENAME-OPEN ')][0][12:])
at = {l.split()[1]: [int(x) for x in l.split()[2:]] for l in lines if l.startswith('ENTRIES ')}
d = [b - a for a, b in zip(at['placed'], at['stop'])]
print('\t'.join(map(str, [cfg, run, r['seconds'], r['reads_ok'], d[0], d[1]] + open(tsv).read().split()[2:])))
PY
        tail -1 "$W/k131-syncs.tsv"
    done
done
