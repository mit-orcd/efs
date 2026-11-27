#!/bin/sh
# K171/K172 controls: ATTEMPTS runs per build, builds alternating so a slow hour hits each alike.
# usage: IOR=... MPIEXEC=... k172_controls.sh OUT WORK ATTEMPTS RDMA_DEV|- NAME=TREE [NAME=TREE...]
# EXTRA: more harness arguments, split on spaces (trace arm: EXTRA='--set-env EFS_OPID_TRACE=1').
set -eu
[ $# -ge 5 ] || { echo "usage: $0 OUT WORK ATTEMPTS RDMA_DEV|- NAME=TREE..." >&2; exit 2; }
: "${IOR:?}" "${MPIEXEC:?}"
out=$1 work=$2 attempts=$3 dev=$4
shift 4
[ "$dev" != - ] || dev=
here=$(cd "$(dirname "$0")" && pwd)
i=1
while [ "$i" -le "$attempts" ]; do
    for arm in "$@"; do
        tag=${arm%%=*}-a$i
        python3 "$here/ior_scaling.py" run --tree "${arm#*=}" --ior "$IOR" --mpiexec "$MPIEXEC" --out "$out" --work "$work" \
            --tag "$tag" --members 6 --runs 1 --np 16 --mounts 4 --easy-b 2g --hard-s 4000 --readback ${dev:+--rdma-dev "$dev"} ${EXTRA:-}
        # A failed run keeps its stores; they fill the work directory and the next quota check refuses.
        w=$work/$tag-n6-r1
        if [ -d "$w" ]; then
            # A client with unresolved writes refuses stop, is detached lazily and can stay in teardown after its
            # members are gone. It is this attempt's own: record it, then end it by exact pid.
            for pid in $(pgrep -x efs-fuse || :); do
                args=$( (tr '\0' ' ' <"/proc/$pid/cmdline") 2>/dev/null) || continue
                case $args in
                *" $w/mnt"*)
                    echo "leftover client $pid: $args" | tee -a "$out/$tag-n6-r1/leftover-clients.txt"
                    kill "$pid" 2>/dev/null || :
                    timeout 30 tail --pid="$pid" -f /dev/null || {
                        echo "$pid survived TERM: KILL" | tee -a "$out/$tag-n6-r1/leftover-clients.txt"
                        kill -9 "$pid" 2>/dev/null || :
                        timeout 30 tail --pid="$pid" -f /dev/null || :
                    }
                    ;;
                esac
            done
            if grep -qF "$w/" /proc/mounts || pgrep -f -- "$w/" >/dev/null; then
                echo "a mount or process is still under $w: stopping" >&2
                exit 1
            fi
            "$HOME/bin/edelete" --force --delete "$w"
        fi
    done
    i=$((i + 1))
done
