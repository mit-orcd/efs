#!/bin/bash
# Run from an exact, fresh source export as root on the AMD test host.
set -Eeuo pipefail
[[ ( $# == 4 || $# == 5 ) && $EUID == 0 ]]
git_id=$1
scratch=$(realpath "$2")
evidence=$(realpath "$3")
port=$4
mode=${5:-fresh}
[[ $mode == fresh || $mode == remount-only ]]
source=$(pwd -P)
[[ $git_id =~ ^[a-f0-9]{40}$ && $port =~ ^[0-9]{5}$ && $port -lt 65533 ]]
[[ $source == "$scratch/src" && $scratch == /tmp/efs-root-posix-* ]]
[[ $evidence == /data1/efs/evidence/* && $evidence != /data1/efs/evidence/ ]]
[[ $(stat -c '%u' "$scratch" "$evidence") == $'0\n0' ]]
original=$evidence/efs
primary=$scratch/mnt-a
runner=tests/posix/posix_root.py
if [[ $mode == fresh ]]; then
    run=$original
    mkdir "$run" "$scratch"/{mnt-a,mnt-b,mnt-c}
else
    run=$evidence/efs-remount-recovery
    runner=$scratch/recovery-source/posix_root.py
    [[ $(cat "$original/source-commit.txt") == "$git_id" && -f $runner ]]
    grep -q 'cleanup_failed=0' "$original/closure.txt"
    ! findmnt -rn -M "$scratch/mnt-a" >/dev/null
    ! findmnt -rn -M "$scratch/mnt-b" >/dev/null
    mkdir "$run" "$run/cases" "$scratch/mnt-c"
    cp "$original/results.json" "$run/results.json"
    sha256sum "$scratch"/recovery-source/*.py > "$run/recovery-source.sha256"
fi
exec > >(tee -a "$run/controller.log") 2>&1
set -x
export EFS_TRANSPORT=tcp
unset MAKEFLAGS EXTRA_DEFS EFS_FAULTS EFS_MEMCHECK EFS_PUT_PHASE_DIAGNOSTICS
export EFS_GIT_ID="$git_id" EFS_GIT_DESCRIBE="${git_id:0:12}" EFS_GIT_BRANCH=test/amd-root-posix-20261204
export EFS_BUILD_TIME
EFS_BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
uname -a
id
awk '/^(Uid|Gid|Groups|Cap):/ || /^Cap[A-Z]/' /proc/self/status
gcc --version > "$run/compiler.txt"
findmnt -T "$evidence"
df -h "$evidence" "$scratch"
printf '%s\n' "$git_id" > "$run/source-commit.txt"
if [[ $mode == fresh ]]; then
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$run/source-files.sha256"
    nice -n 10 make -j6 efsd efs-fuse efs-mgmt > "$run/build.log" 2>&1
    gcc -Wall -Wextra -Werror tests/posix/identity_probe.c -o "$scratch/identity_probe"
    sha256sum efsd efs-fuse efs-mgmt "$scratch/identity_probe" > "$run/binaries.sha256"
else
    sha256sum -c "$original/binaries.sha256" | tee "$run/binaries.verified"
fi
for v in efsd efs-fuse efs-mgmt; do "./$v" --version; done

declare -a servers=() clients=()
declare -A starts=()
record() {
    local pid=$1 kind=$2 path=$3 start
    start=$(awk '{print $22}' "/proc/$pid/stat")
    starts[$pid]=$start
    printf '%s\t%s\t%s\t%s\n' "$pid" "$start" "$kind" "$path" >> "$run/owned.tsv"
}
alive() {
    local observation
    observation=$(awk '{print $22, $3}' "/proc/$1/stat" 2>/dev/null) || return 1
    [[ $observation == "${starts[$1]} "* && $observation != *' Z' ]]
}
stop_owned() {
    local pid=$1
    if alive "$pid"; then
        kill -TERM "$pid"
        for _ in {1..40}; do alive "$pid" || break; sleep 0.25; done
    fi
    if alive "$pid"; then
        kill -KILL "$pid"
        for _ in {1..20}; do alive "$pid" || break; sleep 0.25; done
        ! alive "$pid" || return 1
        wait "$pid" || :
        return 1
    fi
    wait "$pid" 2>/dev/null || :
}
stop_client() {
    local path=$1 pid=$2
    if findmnt -rn -M "$path" >/dev/null; then
        timeout 100 bash scripts/client.sh stop "$path" || return 1
    fi
    if alive "$pid"; then
        for _ in {1..40}; do alive "$pid" || break; sleep 0.25; done
    fi
    ! alive "$pid" && ! mountpoint -q "$path" && wait "$pid"
}
cleanup() {
    local rc=$? bad=0 pid path
    trap - EXIT HUP INT TERM
    set +e
    for path in "$scratch/mnt-b" "$primary"; do
        pid=${clients[1]:-}
        [[ $path == "$primary" ]] && pid=${clients[0]:-}
        [[ -n $pid ]] || continue
        if ! stop_client "$path" "$pid"; then
            bad=1
            timeout 12 bash scripts/client.sh stop --force-discard "$path"
            stop_owned "$pid"
        fi
    done
    for pid in "${servers[@]}"; do stop_owned "$pid" || bad=1; done
    for path in "$scratch/mnt-a" "$scratch/mnt-b" "$scratch/mnt-c"; do
        if findmnt -rn -M "$path"; then bad=1; fi
    done
    for pid in "${servers[@]}" "${clients[@]}"; do
        if alive "$pid"; then bad=1; fi
    done
    printf 'test_exit=%d cleanup_failed=%d\n' "$rc" "$bad" | tee "$run/closure.txt"
    (( bad == 0 )) || exit 2
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

for i in 1 2 3; do
    [[ -z $(ss -ltnH "sport = :$((port+i))") ]]
done
seed="127.0.0.1:$((port+1))"
for i in 1 2 3; do
    store="$original/node-$i"
    if [[ $mode == fresh ]]; then mkdir "$store"; fi
    ep="127.0.0.1:$((port+i))"
    endpoint=("$ep")
    if [[ $mode == fresh ]] && ((i > 1)); then endpoint=(--join "$seed" --listen "$ep"); fi
    ./efsd "${endpoint[@]}" "$store" --quota 2G --discovery-port 0 > "$run/node-$i.log" 2>&1 &
    servers+=("$!")
    record "$!" efsd "$store"
done
for i in 1 2 3; do
    for _ in {1..120}; do
        grep -q 'listening on' "$run/node-$i.log" && break
        alive "${servers[i-1]}" || exit 1
        sleep 0.25
    done
    grep -q 'listening on' "$run/node-$i.log"
done
for _ in {1..30}; do
    timeout 8 ./efs-mgmt status "$seed" > "$run/members.txt" 2>&1 || :
    grep -q 'Cluster nodes (3)' "$run/members.txt" && break
    sleep 1
done
grep -q 'Cluster nodes (3)' "$run/members.txt"
if [[ $mode == fresh ]]; then
# Membership can be visible before the Raft leader can admit mkfs.
for attempt in {1..40}; do
    timeout 8 ./efs-mgmt raft-mkfs "$seed" > "$run/mkfs-$attempt.txt" 2>&1 || :
    if grep -q 'raft-mkfs rc=0 ' "$run/mkfs-$attempt.txt"; then
        break
    fi
    grep -q 'raft-mkfs rc=-15 ' "$run/mkfs-$attempt.txt"
    sleep 0.5
done
grep -q 'raft-mkfs rc=0 ' "$run/mkfs-$attempt.txt"
fi
for i in 1 2 3; do
    timeout 10 ./efs-mgmt raft-status "127.0.0.1:$((port+i))" > "$run/raft-$i.txt"
done

start_client() {
    local path=$1 slot=$2 label=$3 pid
    ./efs-fuse "$seed" "$path" -f -o allow_other,nosuid,nodev > "$run/$label.log" 2>&1 &
    pid=$!
    clients[$slot]=$pid
    record "$pid" efs-fuse "$path"
    for _ in {1..120}; do
        if mountpoint -q "$path" && timeout 3 stat "$path" >/dev/null; then
            findmnt -rn -M "$path"
            return
        fi
        alive "$pid" || return 1
        sleep 0.25
    done
    return 1
}
status=0
if [[ $mode == fresh ]]; then
    start_client "$primary" 0 mount-a
    start_client "$scratch/mnt-b" 1 mount-b
    python3 "$runner" "$primary" "$scratch/identity_probe" --tag amd --evidence "$run" \
        --peer "$scratch/mnt-b" || status=$?
    stop_client "$primary" "${clients[0]}"
    unset 'clients[0]'
fi
primary=$scratch/mnt-c
start_client "$primary" 0 mount-c-remount
python3 "$runner" "$primary" "$scratch/identity_probe" --tag amd --evidence "$run" \
    --after-remount || status=$?
exit "$status"
