#!/usr/bin/env bash
set -euo pipefail
commit=dcf100f2bae4
log=/tmp/efs/logs/$commit-a11client-wrap/a11client-wrap
export EFS_TRANSPORT=tcp
export PATH=$HOME/efs/libfuse/3.18.3/bin:$PATH
for variant in plain wrapped; do
    mount=/tmp/efs/mounts/a11client-wrap-$variant
    if [ "$variant" = plain ]; then
        bin=/tmp/efs/bin/$commit/efs-fuse
    else
        bin=/tmp/efs/bin/$commit-a11client-wrap/efs-fuse
    fi
    test -x "$bin"
    mkdir "$mount"
    screen -dmS "a11client-wrap-$variant" bash -c         'echo "$$" >"$1"; shift; exec "$1" "$2" "$3" -f >"$4" 2>&1'         a11 "$log/$variant.pid" "$bin" 10.1.223.61:24920 "$mount" "$log/$variant.log"
    for i in {1..40}; do
        mountpoint -q "$mount" && break
        sleep 0.25
    done
    mountpoint -q "$mount"
done
