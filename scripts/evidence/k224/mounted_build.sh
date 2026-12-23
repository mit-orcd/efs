#!/bin/bash
# mounted_build.sh: K224 builds on an x86 ORCD host, for devel and for the pre-fix commit, a plain tree, a widened-window client and
# ASan and TSan clients (flags of tests/sanitizer_check.sh); daemons plain. h/<arm>-<variant> is what witness.py runs:
# devel's tests and scripts beside that arm's three binaries.
set -u -o pipefail
S=$HOME/orcd/scratch/efs
DEV=$S/bb5531370e26-a5dcbd9c-k224/src
PRE=$S/a502ddd8b000-a5dcbd9c-k224/src
D=${K224_D:-$S/bb5531370e26-a5dcbd9c-k224} # builds and h/ here; another host group builds its own (-march=native)
W=$DEV/scripts/evidence/k224/witness.py
LD="-lpthread -lm -ldl -libverbs"
FUSE=${K224_FUSE:-/data1/efs/libfuse/3.18.3}

build() { # arm src variant
    local arm=$1 src=$2 v=$3 B=$D/build/$1-$3 extra="" san="" t=efs-fuse
    mkdir -p "$B" && tar -C "$src" -cf - Makefile include src deps scripts tests | tar -C "$B" -xf - || return 1
    case $v in
    asan*) extra="-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic"
           san="-fsanitize=address,undefined" ;;
    tsan*) extra="-fsanitize=thread"; san="-fsanitize=thread" ;;
    esac
    case $v in
    plain) t="efsd efs-fuse efs-mgmt" ;;
    grow) python3 "$W" patch "$B" || return 1 ;;
    asan | tsan) python3 "$W" patch "$B" || return 1 ;; # asan0, tsan0: the unmodified source
    esac
    case $arm-$v in devel-asan | devel-tsan) python3 "$W" patch-chunkgrow "$B" || return 1 ;; esac
    local pre=()
    [ "$arm" = pre ] && pre=(EFS_FUSE_PREFIX="$FUSE" -B)
    [ "$arm" = devel ] && [ -n "${K224_FUSE:-}" ] && pre=(EFS_FUSE_PREFIX="$FUSE")
    if [ -n "$extra" ]; then
        make -C "$B" -j32 $t EXTRA_DEFS="$extra" LDFLAGS="$LD $san" ${pre[@]+"${pre[@]}"} >"$D/build/$arm-$v.log" 2>&1
    else
        make -C "$B" -j32 $t ${pre[@]+"${pre[@]}"} >"$D/build/$arm-$v.log" 2>&1
    fi
    local rc=$?
    echo "built $arm-$v rc=$rc"
    return $rc
}

mkdir -p "$D/build" "$D/h"
for a in "devel $DEV" "pre $PRE"; do
    set -- $a
    for v in ${K224_VARIANTS:-plain grow asan tsan asan0 tsan0}; do
        build "$1" "$2" $v || { echo "DONE build FAILED $1-$v"; exit 1; }
        H=$D/h/$1-$v
        mkdir -p "$H" && tar -C "$DEV" -cf - tests scripts | tar -C "$H" -xf - &&
            cp "$D/build/$1-plain/efsd" "$D/build/$1-plain/efs-mgmt" "$D/build/$1-$v/efs-fuse" "$H/" || { echo "DONE copy FAILED"; exit 1; }
    done
done
sha256sum "$D"/h/*/efsd "$D"/h/*/efs-fuse "$D"/h/*/efs-mgmt | sed "s|$D/h/||" | awk '{print substr($1,1,16), $2}'
for f in "$D"/h/*/efs-fuse; do echo "$f $(ldd "$f" | grep -o 'libfuse3[^(]*' | head -1) asan=$(nm "$f" | grep -c ' __asan_init') tsan=$(nm "$f" | grep -c ' __tsan_init') lockcheck=$(nm "$f" | grep -c idx_mu_held)"; done
echo "DONE build ok"
