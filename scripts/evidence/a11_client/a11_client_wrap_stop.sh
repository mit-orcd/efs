#!/usr/bin/env bash
set -euo pipefail
log=/tmp/efs/logs/dcf100f2bae4-a11client-wrap/a11client-wrap
if [ "$1" = client ]; then
    export PATH=$HOME/efs/libfuse/3.18.3/bin:$PATH
    for variant in plain wrapped; do
        mount=/tmp/efs/mounts/a11client-wrap-$variant
        if mountpoint -q "$mount"; then
            fusermount3 -u "$mount"
        fi
        ! mountpoint -q "$mount"
        if [ -d "$mount" ]; then rmdir "$mount"; fi
    done
else
    store=/data1/12/a11client-wrap
    if [ -s "$log/member.pid" ]; then
        pid=$(cat "$log/member.pid")
        if [ -e "/proc/$pid/cmdline" ]; then
            tr '\0' '\n' <"/proc/$pid/cmdline" | grep -Fx "$store"
            kill -TERM "$pid"
            for i in {1..60}; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
            ! kill -0 "$pid" 2>/dev/null
        fi
    fi
    if [ -d "$store" ]; then
        test "$(findmnt -n -o TARGET -T "$store")" = /data1/12
        rm -r -- "$store"
    fi
fi
