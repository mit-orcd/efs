#!/bin/bash
# Invoked inside the run's screen. Keep every run, including failed ones.
set -euo pipefail
: "${K753_RUN:?}" "${K753_HEAD:?}" "${K753_TREE:?}" "${K753_MOUNT_BASE:?}"
: "${K753_STORE:?}" "${TMPDIR:?}" "${EFS_EVIDENCE_PORTS:?}"
[[ $K753_RUN == "$HOME/orcd/scratch/efs/"* ]]
[[ $K753_TREE == "$K753_RUN"/source ]]
[[ $K753_MOUNT_BASE == /tmp/efs/mounts/* ]]
[[ $K753_STORE =~ ^/data1/[0-9][0-9]/[a-zA-Z0-9-]+$ ]]
[[ $TMPDIR == "$K753_RUN"/tmp ]]
[[ $K753_HEAD =~ ^[0-9a-f]{40}$ ]]
[[ ${1:-} =~ ^[1-9][0-9]*$ ]]
cd "$K753_TREE"

printf 'head=%s host=%s ports=%s transport=tcp\n' "$K753_HEAD" "$(hostname -s)" "$EFS_EVIDENCE_PORTS"
export EFS_RAFT_OBS=1 EFS_READ_PROF=1 EFS_EVIDENCE_REUSE=1 PYTHONDONTWRITEBYTECODE=1
for ((run = 1; run <= $1; run++)); do
    printf -v label 'run-%03d' "$run"
    export K300_PLACE="$(( (run - 1) % 3 + 1 )),$(( run % 3 + 1 ))"
    export EFS_STORE_ROOT="$K753_STORE/$label"
    mkdir "$EFS_STORE_ROOT"
    status=0
    timeout --foreground 900 python3 scripts/evidence/k753/seven_mounts.py \
        --work "$K753_RUN/$label" >"$K753_RUN/$label.log" 2>&1 || status=$?
    printf '%s\n' "$status" >"$K753_RUN/$label.rc"
    printf '%s leaders=%s rc=%s\n' "$label" "$K300_PLACE" "$status"
    # After a harness failure or unexpected residual mount, stop the series.
    if (( status != 0 )) && ! grep -q '^VERDICT K21-stop PASS ' "$K753_RUN/$label.log"; then
        exit "$status"
    fi
    if awk -v prefix="$K753_MOUNT_BASE/$label/" 'index($2, prefix) == 1 { found = 1 } END { exit !found }' /proc/mounts; then
        printf 'Residual mount under %s/%s\n' "$K753_MOUNT_BASE" "$label" >&2
        exit 1
    fi
done
