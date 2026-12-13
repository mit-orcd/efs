#!/bin/bash
# K345: build each arm with the stamps on HOST and run them interleaved beside one load (step1_arms.sh).
# Run on the Mac from the repository, HOST checked out in the tracker (RUNTAG names this run's directories).
# Usage: scripts/evidence/k345/series.sh HOST RUNS RUNTAG NAME=COMMIT...   (load: K345_WRITERS, K345_CPUS)
# Output on HOST: /data1/efs/logs/<first COMMIT>/RUNTAG/{out/,series.txt}; the run is in `screen` session RUNTAG and ends with DONE.
set -euo pipefail
host=$1 runs=$2 run=$3
shift 3
export COPYFILE_DISABLE=1
arms=
for a in "$@"; do
    name=${a%%=*}
    c=$(git rev-parse --verify "${a#*=}^{commit}" | cut -c1-12)
    log=${log:-/data1/efs/logs/$c/$run}
    tree=$(mktemp -d)
    git archive "$c" | tar -x -C "$tree"
    python3 scripts/evidence/k345/step1_stamps.py "$tree"
    python3 scripts/evidence/k345/step2_stamps.py "$tree"
    cp scripts/evidence/k345/step1_arms.sh "$tree/scripts/evidence/k345/"   # the runner of this checkout, not of the commit
    dir=/data1/efs/src/$c-$run
    tar -C "$tree" --no-xattrs -czf - . | ssh -o BatchMode=yes "$host" "mkdir -p $dir $log && tar -xzmf - -C $dir && cd $dir &&
        make -j\$(nproc) EFS_FAULTS=1 efsd efs-mgmt efs-fuse tests/faults/efsd >$log/build-$name.log 2>&1 &&
        echo $name $c \$(./efs-fuse --version | sed -n 2p)"
    rm -rf "$tree"
    arms="$arms $name=$dir"
    first=${first:-$dir}
done
ssh -o BatchMode=yes "$host" "mkdir -p /data1/efs/runs/$run /data1/efs/mounts/$run &&
    SCREENDIR=\$HOME/.screen screen -dmS $run bash -c 'K345_WRITERS=${K345_WRITERS:-40} K345_CPUS=${K345_CPUS:-0} EFS_STORE_ROOT=/data1/efs/runs/$run TMPDIR=/data1/efs/mounts/$run \
        bash $first/scripts/evidence/k345/step1_arms.sh $runs $log/out $arms >$log/series.txt 2>&1'"
