#!/usr/bin/env bash
set -euo pipefail
base=$1
root=$2
short=${base:0:12}
stock="$HOME/efs/src/$short-a11tools-plain"
scratch="$HOME/efs/src/$short-a11tools-scratch"
fuse="$HOME/efs/libfuse/3.18.3"
trap 'echo $? > "$root/build.rc"' EXIT
exec > "$root/build.log" 2>&1
test -d "$fuse"
mkdir "$stock" "$scratch"
tar -xf "$root/source.tar.gz" -C "$stock"
tar -xf "$root/source.tar.gz" -C "$scratch"
printf '%s  %s\n' ab5dd0f7a288b1d9f251263766f278c32e06b689bc4bb635571522ca7795ee9f "$root/k365.diff" | sha256sum -c -
build_dir="/tmp/efs/bin/$short-a11tools"
cd "$stock"
make -j12 EFS_FUSE_PREFIX="$fuse" efs-fuse efs-mgmt efsd
mkdir "$build_dir-plain"
install efs-fuse efs-mgmt efsd "$build_dir-plain/"
cp src/client/write.c "$root/plain-write.c"
cd "$scratch"
git apply --check "$root/k365.diff"
git apply "$root/k365.diff"
cp src/client/write.c "$root/k365-write.c"
python3 - <<'PY'
from pathlib import Path
p = Path("src/client/write.c")
needle = "int completed = !was_complete && dcache_complete_range(e);"
source = p.read_text()
assert source.count(needle) == 2
p.write_text(source.replace(needle,
    "int completed = len >= 16u * 1024u && !was_complete && dcache_complete_range(e);"))
PY
cp src/client/write.c "$root/gate16-write.c"
cp "$root/k365-write.c" src/client/write.c
python3 "$root/variants.py" largest
cp src/client/write.c "$root/largest-write.c"
printf '%s  %s\n' 2fff819ae074119b2d51c545ce6d73078f9ab7af4182a422f927695d85b93730 "$root/gate16-write.c" | sha256sum -c -
printf '%s  %s\n' 330d98194e0e984b1027e13909c6af56b8726d44db6cf18b61e6560fbba3b937 "$root/largest-write.c" | sha256sum -c -
for arm in gate16 largest; do
    cp "$root/$arm-write.c" src/client/write.c
    make -j12 EFS_FUSE_PREFIX="$fuse" efs-fuse
    mkdir "$build_dir-$arm"
    install efs-fuse "$build_dir-$arm/"
done
python3 "$root/instrument_io.py"
for arm in plain gate16 largest; do
    cp "$root/$arm-write.c" src/client/write.c
    make -j12 EFS_FUSE_PREFIX="$fuse" efs-fuse
    mkdir "$build_dir-$arm-diag"
    install efs-fuse "$build_dir-$arm-diag/"
done
sha256sum "$build_dir"-*/* > "$root/builds.sha256"

reader="$HOME/efs/src/$short-a11tools-reader"
mkdir "$reader"
tar -xf "$root/source.tar.gz" -C "$reader"
cd "$reader"
printf '%s  %s\n' cc4b48118ce57ab327921568b3c88340531c3cfae9fbeb7d70f2e27cd2535cb5 "$root/part-a.diff" | sha256sum -c -
printf '%s  %s\n' bf33d7b249afd216ac935253b2d7182975692060f895ff521454ddac863a7407 "$root/a11_buffered_probe.c" | sha256sum -c -
git apply --check "$root/part-a.diff"
git apply "$root/part-a.diff"
make -j12 EFS_FUSE_PREFIX="$fuse" efs-fuse
mkdir "$build_dir-part-a"
install efs-fuse "$build_dir-part-a/"
cc -O3 -Wall -Wextra -Werror -c "$root/a11_buffered_probe.c" -o a11_buffered_probe.o
cp src/client/efs_fuse/ll_run.c "$root/part-a-ll_run.c"
for arm in part-a plain; do
    if [[ "$arm" == plain ]]; then
        git apply -R "$root/part-a.diff"
    fi
    cp src/client/efs_fuse/ll_run.c "$root/$arm-before-hist.c"
    python3 - <<'PY'
from pathlib import Path
p = Path("src/client/efs_fuse/ll_run.c")
text = p.read_text()
anchor = "    EFS_METRIC_SCOPE(EM_FUSE_READ);"
assert text.count(anchor) == 1
p.write_text("#include <stddef.h>\nvoid a11_buffered_size(size_t);\n" +
             text.replace(anchor, anchor + "\n    a11_buffered_size(size);"))
PY
    make -j12 EFS_FUSE_PREFIX="$fuse" LDFLAGS="-lpthread -lm -ldl -libverbs $PWD/a11_buffered_probe.o" efs-fuse
    mkdir "$build_dir-$arm-hist"
    install efs-fuse "$build_dir-$arm-hist/"
    cp "$root/$arm-before-hist.c" src/client/efs_fuse/ll_run.c
done
sha256sum "$build_dir"-*/* > "$root/builds.sha256"
