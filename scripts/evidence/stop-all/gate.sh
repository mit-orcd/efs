#!/bin/bash
# gate.sh DIR SCREEN: whole `make test-all` of DIR/full.gz (`git diff --binary 6ede10a1e <commit> -- .
# ':(exclude)graphify-out' | gzip -9`) on the 6ede10a1e tar, in a screen, private network, mount and pid namespace.
# Results: DIR/tree/summary.txt, DIR/tree/timings.tsv, DIR/gate.rc. Not on a gate host.
W=$1; cd $W || exit 2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse SCREENDIR=$HOME/.screen
mkdir -p tree t && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C tree && (cd tree && zcat ../full.gz | git apply --binary -p1 > ../apply.log 2>&1) || { echo apply-failed; exit 2; }
screen -dmS $2 bash -c "cd $W/tree && EFS_TEST_JOBS=8 TMPDIR=$W/t setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up || exit 2; bash scripts/make_test_summary.sh; exit \$?' > $W/gate.out 2>&1; echo rc=\$? > $W/gate.rc"
screen -ls | grep $2; uptime
