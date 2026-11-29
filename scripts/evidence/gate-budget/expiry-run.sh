#!/bin/bash
# expiry-run.sh WORK TREE LABEL: the flow of `posix_expiry.py --private` once, on
# loopback ports 18510-18513 and outside any namespace: it checks that a non-root
# user is refused, so it fails as namespace root. WORK/exp-LABEL.log keeps the
# output; the first line printed is `LABEL rc=N seconds=S`.
W=$(cd "$1" && pwd) || exit 2; T=$(cd "$2" && pwd) || exit 2; L=$3; C=$W/exp-$L
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export LD_LIBRARY_PATH=$libdir
if ss -ltn | grep -qE ':1851[0-3] '; then echo "ports 18510-18513 busy"; exit 3; fi
mkdir -p "$C/mnt" "$C/peer" "$C/r1" "$C/r2" "$C/tmp"
s=$(date +%s.%N)
( cd "$T" && TMPDIR=$C/tmp timeout 400 /usr/bin/python3 tests/posix/posix_expiry.py "$C/mnt" --suite expiry \
    --peer-mount "$C/peer" --root "$C/r1" --root "$C/r2" --port 18510 --no-posix ) > "$W/exp-$L.log" 2>&1
rc=$?
echo "$L rc=$rc seconds=$(echo "$(date +%s.%N) - $s" | bc)"
grep -c ' PASS' "$W/exp-$L.log"
grep -E 'serving|Traceback|Error|timed out' "$W/exp-$L.log" | sort | uniq -c
echo "mounts left: $(grep -c " $C/" /proc/mounts)"
