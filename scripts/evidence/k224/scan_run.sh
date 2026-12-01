#!/bin/bash
# scan_run.sh OUT: K224 reader-completeness scan. Run from the root of a scratch copy of the tree after
# scan_instrument.py and `make -j all tests/faults/efsd tests/faults/mapttl-client tests/faults/flock-client
# tests/faults/fullwait-client tests/faults/symlink-replay-client tests/nodirect_fs`. Runs mounted tests one at a time
# (ports 19900-19999 unless EFS_EVIDENCE_PORTS is set) and writes OUT/resolved.txt: every distinct call chain that
# touched the client's local table without idx_mu or all directory stripes. Judges nothing itself.
# Needs FUSE, no efsd or efs-fuse of this user running, and no /tmp/efs-k224-chains from an earlier run.
set -u
here=$(cd "$(dirname "$0")" && pwd)
out=${1:?usage: scan_run.sh OUT}; mkdir -p "$out" /tmp/efs-k224-scanrun || exit 2; out=$(cd "$out" && pwd)
pgrep -u "$(id -u)" -x 'efsd|efs-fuse' > /dev/null && { echo "HOST NOT QUIET"; exit 3; }
test -e /tmp/efs-k224-chains && { echo "chains file exists"; exit 3; }
mkdir -p /tmp/efs-k224-bins "$HOME/efs-k224-posixrun" || exit 2
export EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-19900-19999} EFS_EVIDENCE_REUSE=1 TMPDIR=/tmp/efs-k224-scanrun
run() { # label, command...
    label=$1; shift
    start=$(date +%s)
    K224_TEST=$label timeout 600 "$@" > "$out/$label.out" 2>&1
    echo "$label rc=$? seconds=$(( $(date +%s) - start )) left=$(pgrep -u "$(id -u)" -x 'efsd|efs-fuse' | wc -l)"
}
# the posix run asks for a 64G quota: its stores go on the home disk
run posix env TMPDIR="$HOME/efs-k224-posixrun" python3 scripts/evidence/k206/posix_run.py "$out/posix-logs"
for t in test_k131_rename_open test_k206_namespace_live test_k201_mounted test_k217_dropped_read test_k188_held_append test_k188_flush_after_truncate test_k190_size_past_refused test_k121_dirop test_k167_victim_lease_recheck test_k137_shared_append test_k185_read_truncate; do
    run $t python3 tests/$t.py
done
run test_k189_name_matrix python3 tests/test_k189_name_matrix.py root nested --families-ab
run rename-write env K126_ROUNDS=500 K131_WRITE=1 K131_MODES=rdonly,wronly,trunc,creat python3 scripts/evidence/k126/rename_open.py
run rename-onemount env K126_ROUNDS=500 K131_WRITE=1 K131_MODES=rdonly,wronly,trunc,creat python3 scripts/evidence/k126/rename_open.py same
echo "chains: $(wc -l < /tmp/efs-k224-chains 2>/dev/null || echo 0)"
cp /tmp/efs-k224-chains "$out/chains.txt" 2>/dev/null
python3 "$here/scan_resolve.py" "$out/chains.txt" > "$out/resolved.txt"; tail -1 "$out/resolved.txt"
echo "left: procs [$(pgrep -u "$(id -u)" -x 'efsd|efs-fuse' | tr '\n' ' ')] mounts $(grep -c efs-k224 /proc/mounts)"
echo done > "$out/scan.done"
