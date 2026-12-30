#!/bin/bash
# Run on a mount host: ssh HOST 'K676M=/path/to/k676_mounted.py bash -s' < run.sh
# Needs the 19 commits below in the shared source repository (send-src.sh SHA) and libfuse 3.18.3 under ~/efs.
# Change `run` for another run. Edited after the Dec 30 run: each mounted cell now has its own directory, as the
# green mounted K676 cell was re-run by hand; the edited file has not been run as a whole.
K676M=${K676M:?path to k676_mounted.py on this host}
run=k108-ca56; slot=/data1/04; R=$slot/$run
[ -d $slot ] && [ -w $slot ] && findmnt -T $slot -n -o TARGET | grep -q /data1 || { echo "NOTRUN $slot"; exit 1; }
[ -e $R/T ] && { echo "NOTRUN $R already used"; exit 1; }
mkdir -p $R/T $R/l $R/tmp /tmp/efs/mounts/$run; cd $R || exit 1
if ss -ltn | grep -qE ':188[0-9][0-9]\s'; then echo "NOTRUN ports busy"; exit 1; fi
G=$HOME/orcd/scratch/efs/efs-src.git
for r in c73612d23a8f ab98b98e3ab9 efcd7aef2ca9 566c179d34b7 a7ebbe3bc06b d3f5f89baf2c 3cf4a4105dd3 238f963cc9e0 b6c5a5234ba5 b788f1fc03d8 859701f0e9e7 d9c442c5e4af 3c64f1fbeca1 6ea033153925 ee299e72397a a666b6ede788 3e0bb358478a a12bb722b1c9 9a160a3b59cc; do
  mkdir T/$r && git -C $G archive src/$r-tree | tar -x -C T/$r || { echo NOTRUN tree $r; exit 1; }
done
cp T/566c179d34b7/tests/test_k466_release_log.py T/efcd7aef2ca9/tests/
export EFS_STORE_ROOT=$R EFS_TRANSPORT=tcp EFS_TEST_NORMAL_UNMOUNT=1 EFS_EVIDENCE_PORTS=18800-18899 PYTHONDONTWRITEBYTECODE=1
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
# cell NAME TREE COMMAND: one run
cell() { local n=$1 t=$2; shift 2; (cd T/$t && TMPDIR=$R/tmp timeout 900 bash -c "$*") > l/$n.log 2>&1 </dev/null; echo "CELL $n tree=$t rc=$?"; grep -E "^(FAIL|PASS|RED|REC)|Assertion|AssertionError|^RuntimeError|Error:|error:|FAIL " l/$n.log | tail -3 | cut -c1-260; }
u() { cell "$1-$2" $3 python3 tests/$4; }
u k676 red c73612d23a8f test_k676_fallocate_size.py
u k676 green ab98b98e3ab9 test_k676_fallocate_size.py
u k466 red efcd7aef2ca9 test_k466_release_log.py
u k466 green 566c179d34b7 test_k466_release_log.py
pause='ulimit -c 0; sed "/^    struct efs_telemetry \*r = arg;\$/a\    usleep(20000);" src/common/telemetry.c | cc -D_GNU_SOURCE -std=gnu11 -O2 -pthread -Iinclude -x c -c -o pause.o - && cc -D_GNU_SOURCE -std=gnu11 -O2 -pthread -Iinclude tests/test_telemetry.c pause.o src/common/log_ts.c -o contended && ./contended; rc=$?; tail -2 /dev/null; exit $rc'
cell k534-red 566c179d34b7 "$pause"; tail -2 l/k534-red.log | cut -c1-200
cell k534-green a7ebbe3bc06b "$pause"; tail -2 l/k534-green.log | cut -c1-200
u k530 red d3f5f89baf2c test_k530_driver_options.py
u k530 green 3cf4a4105dd3 test_k530_driver_options.py
u k408wb red 238f963cc9e0 test_k408_wb.py
u k408wb green d9c442c5e4af test_k408_wb.py
u k408ticket red b6c5a5234ba5 test_k408_ticket.py
u k408ticket green d9c442c5e4af test_k408_ticket.py
u k408evict red b788f1fc03d8 test_k408_evict.py
u k408evict green d9c442c5e4af test_k408_evict.py
u k408metrics red 859701f0e9e7 test_k408_metrics.py
u k408metrics green d9c442c5e4af test_k408_metrics.py
u k213 red 3c64f1fbeca1 test_k213_whole.py
u k213 green 6ea033153925 test_k213_whole.py
u k604 red ee299e72397a test_k604_fetch_spread.py
u k604 green a12bb722b1c9 test_k604_fetch_spread.py
u k665 red a666b6ede788 test_k665_bucket_keep.py
u k665 green a12bb722b1c9 test_k665_bucket_keep.py
u k667 red 3e0bb358478a test_k667_interrupted_reader.py
u k667 green a12bb722b1c9 test_k667_interrupted_reader.py
cell k467-head d9c442c5e4af "make red-k467"
cell k479-head d9c442c5e4af "make red-k479"
cell k554open-head 9a160a3b59cc "python3 tests/k554_open_edge_red.py"
cell k554flock-head 9a160a3b59cc "python3 tests/k554_flock_attempts.py"
echo UNITS DONE
for p in c73612d23a8f ab98b98e3ab9; do (cd T/$p && timeout 2400 make -j16 efsd tests/faults/efsd efs-mgmt efs-fuse > $R/l/build-$p.log 2>&1); echo "build $p rc=$?"; done
m() { local n=$1 t=$2; shift 2; mkdir $R/m-$n; (cd T/$t && env EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_STORE_ROOT=$R/m-$n TMPDIR=$R/m-$n timeout 3000 "$@") > l/$n.log 2>&1 </dev/null; echo "CELL $n tree=$t rc=$?"; grep -E "^(FAIL|PASS|RED|REC|K[0-9]|fallocate|posix_fallocate)|AssertionError|Error:|FAIL " l/$n.log | tail -6 | cut -c1-260; }
m k676m-red c73612d23a8f env FIXED=1 PYTHONPATH=tests:tests/live python3 -u $K676M
m k676m-green ab98b98e3ab9 env FIXED=1 PYTHONPATH=tests:tests/live python3 -u $K676M
m k439-head ab98b98e3ab9 make test-k439-manual
m k435-head ab98b98e3ab9 make test-k435-manual
m k380-head ab98b98e3ab9 make test-k380-manual
echo mounts $(grep -c $run /proc/mounts) procs $(pgrep -u $USER -f "$R/" | wc -l)
echo ALL DONE
