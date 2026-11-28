#!/bin/bash
# K171 window on fstor007 (page k171-close-flush-deadline-20261125.md section 11), one phase per call.
# usage: STEP=<sha> DEVEL=<sha> FUSE=<libfuse prefix> window.sh prep|build|validate|unit|live|arm|collect|clean
# $IN holds step.patch.gz and devel.patch.gz (git diff --binary 6ede10a1e <sha> -- . ':(exclude)graphify-out'),
# P1's k172_controls.sh and its ior_scaling.py as ior_scaling_p1.py (both from 59e7b756e), and this script.
# STEP is the step 1 head, DEVEL the devel commit it sits on (the control without step 1).
set -euo pipefail
: "${STEP:?}" "${DEVEL:?}" "${FUSE:?}"
IN=$HOME/efs-artifacts/k171-20261125/win
L=$IN/log-$STEP
D=/tmp/efs-k171-step-$STEP B=/tmp/efs-k171-devel-$DEVEL
R=/tmp/efs-k171-run W=/tmp/efs-k171-work V=/tmp/efs-k171-ref T=/tmp/efs-k171-tmp
IOR=$HOME/efs-tools/ior-4.0.0/bin/ior MPIEXEC=$HOME/anaconda3/bin/mpiexec
C=$D/scripts/evidence/k171/content_check.py
die() { echo "window: $*" >&2; exit 1; }
quiet() { if pgrep -x efsd || pgrep -x efs-fuse; then die "an efsd or efs-fuse is running on this host"; fi; }
mkdir -p "$L" "$T"

case ${1:-} in
prep)
    for t in "$D:step" "$B:devel"; do
        dir=${t%:*}
        [ ! -e "$dir" ] || die "$dir exists"
        mkdir "$dir"
        tar -xzf "$HOME/efs-base-6ede10a1e.tar.gz" -C "$dir"
        patch=$IN/${t##*:}.patch.gz
        # empty when that commit is 6ede10a1e itself
        [ "$(gunzip -c "$patch" | wc -c)" = 0 ] || (cd "$dir" && gunzip -c "$patch" | git apply --binary -p1)
    done
    cp "$D/tests/test_k171_close_slow_put.py" "$B/tests/"  # the control runs the same test on the build without step 1
    sha256sum "$D"/src/client/write.c "$B"/src/client/write.c "$C" "$IN"/*.gz "$IN"/k172_controls.sh "$IN"/ior_scaling_p1.py
    df -h /tmp | tail -1
    ;;
build)
    for t in "$D:$STEP" "$B:$DEVEL"; do
        dir=${t%:*}
        (cd "$dir" && EFS_FUSE_PREFIX=$FUSE make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd \
            EFS_GIT_ID="${t##*:}" EFS_GIT_DESCRIBE="k171-${t##*:}" >"$L/build-${t##*:}.log" 2>&1) || die "build failed: $dir"
        echo "$dir warnings=$(grep -c 'warning:' "$L/build-${t##*:}.log" || true)"
        sha256sum "$dir"/efsd "$dir"/efs-fuse "$dir"/efs-mgmt "$dir"/tests/faults/efsd
    done
    ;;
validate)  # the checker on files the real ior wrote to local disk: all blocks equal, one flipped byte fails
    [ ! -e "$V" ] || die "$V exists"
    export PATH=$HOME/anaconda3/bin:$PATH  # as in the arm: mpiexec, and the python3 the harness runs the checker with
    mkdir -p "$V/view/ior0/easy" "$V/view/ior0/hard" "$V/logs"
    "$MPIEXEC" -n 4 "$IOR" -a POSIX -e -i 1 -t 47008 -b 47008 -s 4000 -o "$V/view/ior0/hard/f" -w -k >"$V/logs/ior-hard_write.log" 2>&1
    "$MPIEXEC" -n 4 "$IOR" -a POSIX -F -e -i 1 -t 2m -b 64m -o "$V/view/ior0/easy/f" -w -k >"$V/logs/ior-easy_write.log" 2>&1
    check() { python3 "$C" check --phase "$1" --view "$V/view" --logs "$V/logs" --np 4 --mounts 1 --easy-b 64m --hard-s 4000; }
    python3 "$C" selftest
    for p in hard easy; do
        check $p >"$L/validate-$p.json" || die "checker did not pass on ior's own $p files"
        grep -m1 -E '"(verdict|signature)"' "$L/validate-$p.json"
    done
    python3 -c 'import sys
with open(sys.argv[1], "r+b") as f:
    f.seek(100000); b = f.read(1)[0]; f.seek(100000); f.write(bytes([b ^ 0x5a]))' "$V/view/ior0/hard/f"
    rc=0; check hard >"$L/validate-flipped.json" || rc=$?
    [ "$rc" = 1 ] || die "checker rc=$rc on a flipped byte"
    "$HOME/bin/edelete" --force --delete "$V"
    echo "validate ok"
    ;;
unit)
    cd "$D"
    TMPDIR=$T python3 tests/test_k171_held_unit_deadline.py 2>&1 | tee "$L/unit.log"
    TMPDIR=$T python3 scripts/evidence/k171/held_unit_mutants.py 2>&1 | tee "$L/mutants.log"
    ;;
live)  # every form is run and reported; one failure does not hide the next
    quiet
    bad=0
    for t in "$D::fixed" "$D:guard:guard" "$B:devel:control"; do
        dir=${t%%:*} rest=${t#*:}
        mode=${rest%%:*} name=${rest##*:}
        rc=0
        (cd "$dir" && TMPDIR=$T timeout 900 python3 tests/test_k171_close_slow_put.py $mode >"$L/live-$name.log" 2>&1) || rc=$?
        echo "live $name rc=$rc: $(tail -1 "$L/live-$name.log")"
        [ "$rc" = 0 ] || bad=1
    done
    exit $bad
    ;;
arm)  # P1's ctlt.sh with our out and work directories and one arm
    quiet
    [ ! -e "$R" ] && [ ! -e "$W" ] || die "$R or $W exists"
    h=$R/h/scripts/evidence/ior
    mkdir -p "$h"
    cp "$IN/k172_controls.sh" "$IN/ior_scaling_p1.py" "$h/"
    cp "$C" "$h/ior_scaling.py"
    export PATH=$HOME/anaconda3/bin:$PATH
    cd "$R"
    { date; cat /proc/loadavg; df -h /tmp; pgrep -af 'efsd|efs-fuse|bin/ior|make_test_summary|sanitizer_check' || echo 'no other run'
      sha256sum "$h"/* "$D"/efsd "$D"/efs-fuse "$D"/efs-mgmt "$IOR"; } >ctlt.start
    rc=0
    EXTRA="--set-env EFS_PUT_TICKET_DBG=1 --set-env EFS_OPID_TRACE=1" IOR=$IOR MPIEXEC=$MPIEXEC \
        sh "$h/k172_controls.sh" "$R/ctlt" "$W" 6 mlx5_0 step1-trace="$D" >ctlt.out 2>&1 || rc=$?
    echo "arm rc=$rc $(date)" | tee arm.done
    exit "$rc"
    ;;
collect)
    A=$IN/arm-$STEP
    [ ! -e "$A" ] || die "$A exists"
    mkdir "$A"
    cp -r "$R/ctlt" "$R/ctlt.start" "$R/ctlt.out" "$R/arm.done" "$R/h" "$A/"
    cp -r "$L" "$A/window-logs"
    (cd "$A" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + >SHA256SUMS)
    wc -l "$A/SHA256SUMS"; sha256sum "$A/SHA256SUMS"; du -sh "$A"
    ;;
clean)  # only our trees matter: another owner's daemons do not block this
    for dir in "$R" "$W" "$V" "$T" "$D" "$B"; do
        [ -e "$dir" ] || continue
        ! grep -qF "$dir/" /proc/mounts || die "mount under $dir"
        ! pgrep -af -- "$dir/" || die "a process is using $dir"
        "$HOME/bin/edelete" --force --delete "$dir"
    done
    ls -d /tmp/efs-k171* 2>/dev/null || echo "no /tmp/efs-k171* left"
    ;;
*)
    die "usage: window.sh prep|build|validate|unit|live|arm|collect|clean"
    ;;
esac
