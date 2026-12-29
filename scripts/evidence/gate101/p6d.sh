#!/bin/bash
# Part 6d of the 1.0.1 gate: K109 stalled-member clean unmount, four forms (from K497's cells2.sh on claude/k497-landing):
#   --runs 3 --refused 1 ; --park --runs 1 ; --sigstop --runs 1 ; --silent2   (each with --keep; stores under $STORE)
# Host fcstor006 (ORCD). Minutes: 2 MEASURED on devel 73b3bbaf1ece (17:27-17:29, four forms, passed). --small: the first form with --runs 2 --refused 1: one run does not reach the assertion
# "node 3 never answered a fence with an error"; two runs do (measured).
. "$(dirname "$0")/common.sh"
# gate_count_k109 OUT FORM: the cell exits 0 on its own judgement; this part counts its outcome lines too and prints one
# COUNT line per form. Returns 1 unless every run asked by FORM is there once with ok, and the cell's total says the same.
gate_count_k109() {
    python3 - "$1" "$2" <<'PY'
import re, sys
out, form = sys.argv[1], sys.argv[2]
text = open(out, errors='replace').read()
opt = lambda name: int((re.search(rf'--{name} (\d+)', form) or [0, 0])[1])
if '--silent2' in form:
    want = {'silent2': 1}
    got = {'silent2': re.findall(r'^silent2: node 1 stopped .* ok=([01]);', text, re.M)}
else:
    want = {'stalled=1': opt('runs'), 'stalled=2': opt('refused')}
    got = {k: re.findall(rf'^{k} run=\d+ .* ok=([01])$', text, re.M) for k in want}
    if '--park' in form or '--sigstop' in form:
        want['node 1 stop'] = 1
        got['node 1 stop'] = [str(int(rc == '0')) for rc in re.findall(
            r'^node 1 stopped with fence workers waiting on the stopped node 3: exit (-?\d+) in ', text, re.M)]
asked = sum(want.values())
reached = sum(len(v) for v in got.values())
passed = sum(v.count('1') for v in got.values())
total = re.findall(r'^(PASS|FAIL) (\d+)/(\d+)$', text, re.M)
ok = asked > 0 and all(len(got[k]) == n and got[k].count('1') == n for k, n in want.items()) and total == [('PASS', str(asked), str(asked))]
print(f'COUNT k109 [{form}]: asked {asked}, reached {reached}, passed {passed}' + ('' if ok else f'; SHORT (cell total {total})'))
sys.exit(0 if ok else 1)
PY
}
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    gate_faults || return 1
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    gate_hooks faults $T/efs-fuse $T/efsd $T/tests/faults/efsd || return 1
    local rc=0 n=0 form tag
    if [ "$SMALL" = 1 ]; then forms=("--runs 2 --refused 1"); else forms=("--runs 3 --refused 1" "--park --runs 1" "--sigstop --runs 1" "--silent2"); fi
    mkdir -p $D/k109
    for form in "${forms[@]}"; do
        n=$((n+1)); tag="form$n"
        local sdir=$STORE/k109-$tag-$RUNID; mkdir -p $sdir/tmp
        ( cd "$T" && EFS_STORE_ROOT=$sdir TMPDIR=$sdir/tmp EFS_EVIDENCE_PORTS=19760-19799 timeout 600 python3 -u tests/live/k109_stalled_member_unmount.py $form --keep ) > $D/k109/$tag.out 2>&1
        local r=$?; echo "k109 [$form] rc=$r"; tail -1 $D/k109/$tag.out | cut -c1-160
        [ $r -eq 0 ] || rc=1
        gate_count_k109 $D/k109/$tag.out "$form" || rc=1
        ( cd "$sdir" && find . -type f \( -name '*.log' -o -name '*.out' -o -name '*.txt' \) -exec cp --parents {} "$D/k109/$tag-logs/" \; ) 2>/dev/null
    done
    return $rc
}
gate_main p6d fcstor006 cluster 2 "1.0.1 gate part 6d: K109 stalled-member clean unmount (four forms, from K497 cells2.sh)" body "$@"
