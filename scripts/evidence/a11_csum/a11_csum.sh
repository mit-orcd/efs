#!/bin/sh
# Run from the source root. Output goes to the caller's task-owned directory.
set -eu
out=${1:?specify a task-owned output directory}
cc=${CC:-cc}
mkdir -p "$out"
out=$(cd "$out" && pwd)
"$cc" --version | sed -n '1p'
uname -snrm
flags=$(sed -n 's/^flags[[:space:]]*: //p' /proc/cpuinfo | sed -n '1p')
case " $flags " in
    *" avx2 "*" sse4_1 "*) ;;
    *" sse4_1 "*" avx2 "*) ;;
    *) echo "AVX2 and SSE4.1 required" >&2; exit 1 ;;
esac
build() {
    isa=$1
    shift
    "$cc" -std=c11 -O3 -march=x86-64 -Wall -Wextra -Werror \
        -Iinclude -Ideps/blake3 "$@" \
        src/common/checksum.c scripts/evidence/a11_csum/a11_csum.c deps/blake3/blake3.c \
        deps/blake3/blake3_dispatch.c deps/blake3/blake3_portable.c \
        deps/blake3/blake3_sse2.c -pthread -o "$out/$isa"
}
build sse2 -DBLAKE3_NO_AVX512 -DBLAKE3_NO_SSE41 -DBLAKE3_NO_AVX2
# Compile feature-specific objects separately to keep dispatch and caller generic.
"$cc" -O3 -msse4.1 -c deps/blake3/blake3_sse41.c -o "$out/sse41.o"
"$cc" -O3 -mavx2 -c deps/blake3/blake3_avx2.c -o "$out/avx2.o"
build avx2 -DBLAKE3_NO_AVX512 "$out/sse41.o" "$out/avx2.o"
variant=avx2
lanes=8
case " $flags " in
    *" avx512f "*" avx512vl "*|*" avx512vl "*" avx512f "*)
        "$cc" -O3 -mavx512f -mavx512vl -c deps/blake3/blake3_avx512.c -o "$out/avx512.o"
        build avx512 "$out/sse41.o" "$out/avx2.o" "$out/avx512.o"
        variant=avx512
        lanes=16
        ;;
esac
sha256sum "$out/sse2" "$out/$variant"
for round in 1 2 3 4 5 6; do
    if [ "$((round % 2))" -eq 1 ]; then order="sse2 $variant"
    else order="$variant sse2"; fi
    for isa in $order; do
        printf 'round=%s ISA=%s\n' "$round" "$isa"
        if [ "$isa" = sse2 ]; then "$out/$isa" 4
        else "$out/$isa" "$lanes"; fi
    done
done
