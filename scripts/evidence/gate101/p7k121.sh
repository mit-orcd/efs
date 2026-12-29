#!/bin/bash
# 1.0.2 release run, one step of its own: the storm arm of scripts/evidence/k121/cells.py over TCP, built and run as
# its page "Mounted cells" says (20 rounds, three members on loopback). It judges errors and time ONLY: it reads no size
# and no byte, so it is no content check. Sizes and bytes beside shrinks are judged in part 1 by
# test_k208_shrink_beside_fsync, test_k121_repack and the late_truncate lines.
# FAIL: any errno other than 0 from a call, or a call of 30 s or more. NOTRUN: no shrink, or an expected line missing.
# Usage: p7k121.sh COMMIT [HOST]   (COMMIT holds K121's join)
. "$(dirname "$0")/common.sh"
# k121_judge OUTPUT RC: prints the verdict from cells.py's lines. Returns 0 PASS, 1 FAIL, 3 NOTRUN.
k121_judge() {
    python3 - "$1" "$2" <<'PY'
import re, sys
text, rc = open(sys.argv[1], errors='replace').read(), int(sys.argv[2])
fail, missing = [], []
for call in ('unlink', 'rename', 'chmod', 'utimens'):
    m = re.search(rf'^{call}: rounds (\d+) errno (\{{.*?\}}) longest ([\d.]+) s; truncate\(\) shrinks (\d+) errno '
                  r'(\{.*?\}) longest ([\d.]+) s$', text, re.M)
    if not m:
        missing.append(f'no {call} line')
        continue
    rounds, errs, longest, shrinks, terrs, tlong = m.groups()
    for who, e, t in ((call, errs, longest), (f'truncate() beside {call}', terrs, tlong)):
        if e != '{}':
            fail.append(f'{who}: errno {e}')
        if float(t) >= 30:
            fail.append(f'{who}: a call of {t} s')
    if rounds != '20' or shrinks == '0':
        missing.append(f'{call}: rounds {rounds}, shrinks {shrinks}')
applied = re.search(r'^server: shrinks applied (\d+),', text, re.M)
if not applied or applied[1] == '0':
    missing.append('no shrink applied on the server')
if not re.search(r'^RESULT (NUMBERS|BASE)', text, re.M):   # "BASE" is the wording before 8e12dd355d
    missing.append('no RESULT line with numbers')
if rc in (124, 137):
    fail.append('the run did not end in its time: a call that does not return')
if re.search(r'^OSError|^\w*Error: \[Errno', text, re.M):
    fail.append('a call raised outside the counted ones')
if rc and not fail and not missing:
    missing.append(f'cells.py exited {rc}')
code = 1 if fail else 3 if missing else 0
print('STORM ' + ['PASS: no errno, no call of 30 s (sizes and bytes are not read)', 'FAIL: ' + '; '.join(fail), '',
                  'NOTRUN: ' + '; '.join(missing)][code])
sys.exit(code)
PY
}
body() {
    export EFS_TRANSPORT=tcp
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID ;; *) export EFS_MOUNT_ROOT=$MROOT ;; esac
    mkdir -p $EFS_MOUNT_ROOT $STORE/t || return 1
    (cd $T && make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd > $D/build.log 2>&1) || return 1
    gate_hooks faults $T/efs-fuse $T/tests/faults/efsd || return 1
    (cd $T && EFS_STORE_ROOT=$STORE TMPDIR=$STORE/t EFS_EVIDENCE_PORTS=19760-19799 PYTHONUNBUFFERED=1 \
        timeout -k 30 1800 python3 scripts/evidence/k121/cells.py storm) > $D/storm.out 2>&1
    local ran=$? rc
    cat $D/storm.out
    k121_judge $D/storm.out $ran > $D/verdict.out; rc=$?
    cat $D/verdict.out
    [ $rc = 3 ] && cp $D/verdict.out $D/notrun.txt
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fcstor004;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p7k121 "$HOST_ARG" cluster 10 "1.0.2 gate: K121 storm, errors and the longest call over TCP" body "$@"
