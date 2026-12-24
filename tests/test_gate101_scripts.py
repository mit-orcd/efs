#!/usr/bin/env python3
"""The 1.0.1 gate's readers check themselves on the lines the parts write, so that a changed line is caught by make test."""
import re, subprocess, sys, tempfile
from pathlib import Path

gate = Path(__file__).resolve().parents[1] / 'scripts/evidence/gate101'
# D117: a part that can mount sends the mounts of a numbered-slot host to /tmp/efs/mounts (without it they land under
# /data1/NN). Every p*.sh carries the line or is named here with the reason and the text that shows it.
MOUNT_LINE = re.compile(r'EFS_MOUNT_ROOT=(/tmp/efs/mounts/|\$MROOT\b)')
EXEMPT = {  # part: (file that shows it, text there, why no line)
    'p1b.sh': ('p1b.sh', '--mount-dir "$mountfresh"', 'run_fault_gate.py mounts under --mount-dir, from the mount root'),
    'p7e.sh': ('p7e.sh', 'd=/data1/efs/runs/$run', 'runs on the VM efs4 only, which has no numbered slot'),
    'p8.sh': ('../compat101/gate.sh', 'CELL_MNT=/tmp/efs/mounts/$run', 'its cells mount under CELL_MNT'),
    'p8b.sh': ('../compat101/gate.sh', 'CELL_MNT=/tmp/efs/mounts/$run', 'its cells mount under CELL_MNT'),
    'p9.sh': ('../k475/takeover.sh', 'MNT=$(mounts_of "$CLIENT"', 'mounts under the tracker\'s mount_root'),
}
LATER = ()  # parts that lack the line until a named commit adds it
where = Path(sys.argv[1]) if len(sys.argv) > 1 else gate  # an argument checks another copy of the parts
parts = sorted(p.name for p in where.glob('p[0-9]*.sh'))
bad = [f'{n}: no EFS_MOUNT_ROOT line' for n in parts if n not in EXEMPT and n not in LATER and not MOUNT_LINE.search((where / n).read_text())]
bad += [f'{n}: has the line now; take it off LATER' for n in LATER if MOUNT_LINE.search((where / n).read_text())]
bad += [f'{n}: exempt ({why}), but {f} no longer shows it' for n, (f, text, why) in EXEMPT.items() if text not in (gate / f).read_text()]
if bad or len(parts) < 20:
    sys.exit('mount root (%d parts):\n' % len(parts) + '\n'.join(bad))

checks = [[sys.executable, str(gate / script), '--self-check']
          for script in ('collect_results.py', 'p7_judge.py', 'p7_ab.py', 'k508_blocks.py',
                         '../k518/window_reach.py')]
checks += [['bash', str(gate / 'test_gate_hooks.sh')], ['bash', str(gate / 'test_gate_rdma.sh')], [sys.executable, str(gate / 'test_p3_judge.py')]]
checks += [[sys.executable, str(gate / 'test_p1_judge.py')], ['bash', str(gate / 'test_pair_load_checks.sh')]]
for check in checks:
    # their output only on failure: a passing command's text with a verdict word in it is counted as not run
    r = subprocess.run(check, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit('%s: rc %d\n%s' % (' '.join(check), r.returncode, r.stdout))
# common.sh's release branch, on a repository of its own, with the tracker and the part's body stubbed: nothing is booked or started
release = r"""
set -e; cd "$1"; git init -q . ; for m in one two; do git -c user.name=t -c user.email=t@t commit -q --allow-empty -m $m; done
export GATE_ROOT=$1 CLAUDE_CODE_HOST_SESSION_ID=t GATE_SEND=/dev/null GATE_CHECKOUT=/dev/null GATE_DRY=$1/run.sh GATE_ORCD=/dev/null
. "$2/common.sh"; GATE_DIR=$1; cp "$2/check_rows.py" .
curl() { echo '[{"name":"h","store_root":"/data1/efs/runs/<run>","mount_root":"/m/<run>"}]'; }
body() { :; }
part() { rm -f run.sh; printf 'row\tstatus\twhere\n%s\t%s\t%s\n' K1 $1 $(git rev-parse HEAD~1) > part7-rows.tsv
         (GATE_RELEASE=HEAD gate_main p7a h cluster 1 x body $2) > out 2>&1; }
! part devel HEAD~1 && grep -q 'is not GATE_RELEASE' out && [ ! -e run.sh ] || { echo "other commit not refused"; cat out; exit 1; }
! part PLACEHOLDER HEAD && grep -q '^STOP row K1' out && grep -q 'no part started' out && [ ! -e run.sh ] || { echo "row stop did not stop"; cat out; exit 1; }
part devel HEAD && grep -q '^echo "RESULT $PART $C $st (rc ' run.sh || { echo "release RESULT line is tagged or missing"; cat out; exit 1; }
# the stubs above are overrides: without GATE_DRY a release run refuses them, before anything is sent or booked
unset GATE_DRY; ! part devel HEAD && grep -q 'set by the caller: GATE_CHECKOUT GATE_SEND' out || { echo "stubbed booking not refused"; cat out; exit 1; }
# p7e.sh books for itself (no gate_main, no dry path): a release run of it refuses the same
! GATE_COORD=$1 GATE_RELEASE=HEAD bash "$2/p7e.sh" HEAD > out 2>&1 && grep -q 'set by the caller: GATE_COORD GATE_CHECKOUT GATE_SEND' out || { echo "p7e: stubbed booking not refused"; cat out; exit 1; }
"""
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run(['bash', '-c', release, 'release', tmp, str(gate)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit('common.sh release branch: rc %d\n%s' % (r.returncode, r.stdout))
print('PASS: gate101 readers check themselves (%d)' % (len(checks) + 1))
