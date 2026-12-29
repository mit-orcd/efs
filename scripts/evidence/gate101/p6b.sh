#!/bin/bash
# Part 6b of the 1.0.1 gate: SIT row k22-snapshot-import-1gib (row label from tcp-h15.cmds; 1 rep), the second SIT row. Host fcstor004 (ORCD).
# What the test proves: every group's leader snapshots past a SIGSTOPped member four times (tests/test_k22_snapshot_import.py, stop loop),
# then the resume installs a snapshot and the member catches up. The 1 GiB in the row name is its script's design note, not a checked size:
# the reached snapshot size is written beside the result when the run ends.
# Minutes: UNMEASURED. The test sets EFS_RAFT_DBG=1 (tests/test_k22_snapshot_import.py:60), which prints two lines per applied create
# (src/server/raft_host.c:1012), so any time from this row is WITH EFS_RAFT_DBG, not the product's speed. The only timed snapshot import
# on record is 249.6 s (build 58b87f0ed, size not stated in its page). Progress: $D/progress.txt gets one line per minute while the row
# runs (time, n1.log bytes, last applied create index on the first member's log), and $D/sit2 shows the step lines.
. "$(dirname "$0")/common.sh"
hb() {
    while sleep 60; do
        local n s idx
        n=$(find "$STORE" -maxdepth 3 -name 'n1.log' 2>/dev/null | head -1)
        s=$(stat -c %s "$n" 2>/dev/null)
        idx=$(tail -c 4000 "$n" 2>/dev/null | grep -o 'applied create index=[0-9]*' | tail -1)
        echo "$(date +%H:%M:%S) n1.log=${s:-none} bytes ${idx:-no applied line yet}" >> $D/progress.txt
    done
}
# p6b_steps LOG: each snapshot step's seconds beside 1.0.1's release run (e94194048dd9, p6b/215434, 6,520 s)
p6b_steps() {
    python3 - "$1" <<'PY'
import re, sys
text = open(sys.argv[1], errors='replace').read()
for name, pat, old in (('four snapshots past the stopped member', r'four times; elapsed (\d+) s', 6266),
                       ('install after resume', r'INSTALLED a snapshot (\d+) s after', 127),
                       ('caught up after resume', r'caught up (\d+) s after', 185),
                       ('drain after the load stopped', r'applied every commit (\d+) s after', 0)):
    m = re.search(pat, text)
    if not m:
        print(f'STEP 6b {name}: not reached (1.0.1 {old} s)')
        continue
    new = int(m[1])
    slow = new > old * 1.2 and new - old > 5   # 1.0.1 drained in 0 s: seconds of noise are no finding
    print(f'STEP 6b {name}: {new} s, 1.0.1 {old} s' + (': FINDING, over 20 % slower' if slow else ''))
PY
}
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    gate_faults || return 1
    make -j16 EFS_FAULTS=1 -C "$T" efs-fuse efs-mgmt efs-bench tests/faults/efsd tests/faults/fullwait-client > $D/faults-build.log 2>&1 || return 1
    gate_hooks faults $T/efs-fuse $T/tests/faults/efsd || return 1
    local cmds="$T/scripts/evidence/task-ey/controller/h/tcp-h15.cmds"
    if [ "$SMALL" = 1 ]; then head -1 "$cmds" > $D/row.cmds; else cut -f1-3 "$cmds" > $D/row.cmds; fi
    local rc=0
    grep -v '^k22-leader' $D/row.cmds > $D/row2.cmds
    export PYTHONUNBUFFERED=1
    hb & local hbpid=$!
    echo "$(date +%H:%M:%S) step: start k22-snapshot-import-1gib" | tee -a $D/progress.txt
    bash "$T/scripts/evidence/x6/run_cmds.sh" "$T" "$FAULTS" "$D/sit2" si tcp "$D/row2.cmds" || rc=$?
    kill $hbpid 2>/dev/null; wait $hbpid 2>/dev/null
    p6b_steps "$D"/sit2/si/k22-snapshot-import-1gib-1.log 2>&1 | tee -a $D/progress.txt
    gate_count_sit "$D/sit2/si" || { rc=${rc:-0}; [ $rc -eq 0 ] && rc=3; }
    # the reached snapshot size, beside the result: the last snapshot index per group against the stopped member's match,
    # and the leader log size (the test records indexes, not bytes; the log size is the text the run wrote)
    local smp; smp=$(find "$STORE" -maxdepth 2 -name samples.log 2>/dev/null | head -1)
    [ -n "$smp" ] && { echo "SIZE 6b: last sample: $(tail -2 "$smp" | tr "\n" " ")"; echo "SIZE 6b: leader n1.log bytes $(stat -c %s "$(dirname "$smp")/n1.log" 2>/dev/null) with EFS_RAFT_DBG"; } | tee -a $D/progress.txt
    echo "$(date +%H:%M:%S) step: end k22-snapshot-import-1gib rc=$rc" | tee -a $D/progress.txt
    return $rc
}
GATE_DEEPEST=/tmp/efs-x6-k22-snapshot-import-1gib-XXXXXX   # run_cmds.sh: TMPDIR of the cell
gate_main p6b fcstor004 performance 0 "1.0.1 gate part 6b: SIT row k22-snapshot-import-1gib (four snapshots past a stopped member; with EFS_RAFT_DBG)" body "$@"
