#!/bin/bash
# The one-member-killed write cell (as scripts/evidence/k558/cells.sh builds it): test_k106_halt_fsync_live.py with
# SIGKILL in place of SIGSTOP/SIGCONT. usage, in a built tree: killed.sh LOGDIR STOREDIR (both new), mlx5_2 for rdma.
L=$1; S=$2; mkdir "$L" "$S" "$S/s" "$S/t" || { echo "RESULT exists"; exit 1; }
python3 - <<'PY' || exit 1
from pathlib import Path
src = Path('tests/test_k106_halt_fsync_live.py').read_text()
a, b = 'c.procs[STOP].send_signal(signal.SIGSTOP)', 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join'
assert src.count(a) == 1 and src.count(b) == 1
Path('tests/cell_killed.py').write_text(
    src.replace(a, "c.stop(STOP, signal.SIGKILL); print('  member killed', flush=True)").replace(b, 'pass\n        th.join'))
PY
export EFS_STORE_ROOT=$S/s TMPDIR=$S/t EFS_MOUNT_ROOT=/tmp/efs/mounts/$(basename "$L") MEMBER_PROOF=1
mkdir -p "$EFS_MOUNT_ROOT"
for tr in tcp rdma; do for m in 0 1; do
  e="K106_TRANSPORT=$tr EFS_TRANSPORT=$tr K106_META=$m K106_QUOTA=16G"; [ $tr = rdma ] && e="$e EFS_RDMA_DEV=mlx5_2"
  timeout 600 env $e EFS_EVIDENCE_PORTS=23520-23580 python3 tests/cell_killed.py > "$L/$tr-meta$m.log" 2>&1
  echo "RESULT $tr-meta$m rc=$? $(date +%H:%M:%S)"
done; done
echo "RESULT done"
