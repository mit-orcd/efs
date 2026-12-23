#!/usr/bin/env bash
# Run inside a screen with its log in the designated log directory.
set -euo pipefail

tree=${1:?source tree}
run=${2:?private run name}
source_commit=${3:?tested devel commit}
verify_commit=${4:?verification commit}
ports=${5:?reserved private port range}
[[ $(hostname -s) == node9900 && $run =~ ^k113b-[a-z0-9-]+$ ]]
[[ $source_commit =~ ^[0-9a-f]{40}$ && $verify_commit =~ ^[0-9a-f]{40}$ ]]
[[ $ports =~ ^[0-9]+-[0-9]+$ ]]
scratch="${HOME:?}/orcd/scratch/efs/$run"
[[ $tree == "$scratch/tree" && -d $tree ]]
logs="/data1/efs/logs/${source_commit:0:12}/$run"
[[ -d $logs && -w $logs && -x $logs ]]
cd "$tree"

finish() {
    local rc=$?
    printf '%s\n' "$rc" > "$logs/run.rc"
    printf 'K113 b exit=%s utc=%s\n' "$rc" "$(date -u +%FT%TZ)"
}
trap finish EXIT
printf 'devel=%s verification=%s utc=%s host=%s ports=%s\n' \
    "$source_commit" "$verify_commit" "$(date -u +%FT%TZ)" "$(hostname -f)" "$ports"

export TMPDIR="$scratch/tmp" EFS_STORE_ROOT="/data1/efs/runs/$run"
export K22_KEEP=1 K22_EVIDENCE_MOUNTS="/data1/efs/mounts/$run"
export EFS_TEST_NORMAL_UNMOUNT=1 PYTHONDONTWRITEBYTECODE=1
export K22_EVIDENCE_HOST=172.16.99.0
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0 EFS_EVIDENCE_PORTS="$ports"
unset EFS_FAULT_SNAP_BYTES EFS_RAFT_SNAP_BYTES K22_STOP_DEADLINE K22_CATCH_BOUND K22_DRAIN_BOUND
unset K22_QUOTA K22_BIG_RING K22_RSS_FACTOR K22_RSS_SLACK MEMBER_PROOF

mountpoint -q /data1
for parent in /data1/efs/runs /data1/efs/mounts; do
    [[ -d $parent && -w $parent && -x $parent ]]
done
[[ -d /sys/class/infiniband/$EFS_RDMA_DEV/device && -r /dev/fuse && -w /dev/fuse ]]
command -v fusermount3
df -h /data1 "$scratch" "$logs"
df -i /data1 "$scratch"
mkdir "$TMPDIR" "$EFS_STORE_ROOT" "$K22_EVIDENCE_MOUNTS"
PYTHONPATH=tests python3 -c 'from store_root import store_root; print("store root:", store_root())'

make -j4 tests/faults/efsd efs-fuse efs-mgmt efs-bench > "$logs/build.log" 2>&1
sha256sum tests/faults/efsd efs-fuse efs-mgmt efs-bench
printf 'POSIX workload start utc=%s\n' "$(date -u +%FT%TZ)"
mkdir "$logs/work"
TMPDIR="$logs/work" PYTHONUNBUFFERED=1 bash scripts/evidence/k22/k22_snapshot_import.sh "$tree"
