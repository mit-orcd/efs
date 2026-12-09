#!/usr/bin/env bash
set -euo pipefail
test "$#" = 2
kit=$(cd "$(dirname "$0")" && pwd)
repo=$1
out=$2
rev=cf3d54f97fc799a76237d3f09011e49374bdf5e5
mkdir "$out"
out=$(cd "$out" && pwd)
git -C "$repo" archive "$rev" include | tar -x -C "$out"
python3 "$kit/extract-bench.py" "$repo" "$rev" "$out"
cc --version >"$out/compiler.txt"
uname -a >"$out/host.txt"
set -x
cc -std=c11 -O3 -fno-lto -Wall -Wextra -D_DARWIN_C_SOURCE -I"$out/include" -I"$out" \
  "$kit/owner-bench.c" "$out/parser.c" -o "$out/owner-bench"
"$out/owner-bench" >"$out/owner-bench.csv"
