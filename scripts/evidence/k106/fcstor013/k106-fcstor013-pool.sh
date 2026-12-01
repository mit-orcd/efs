#!/bin/bash
# k106-fcstor013-pool.sh <dir>: on <dir>/tree, inside a private network namespace (nothing can listen on a host port),
# the pool harness plain, under TSan and under ASan+UBSan, and the receive-timeout harness (K223 stop). The K109 test
# mounts, which the namespace refuses: run it outside (k106-fcstor013-queue.sh k109).
if [ "$2" != inside ]; then
  exec unshare -rn sh -c "ip link set lo up && exec unshare -U --map-user=$(id -u) --map-group=$(id -g) bash $0 $1 inside"
fi
D=$1; export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib TMPDIR=$D/tmp EFS_EVIDENCE_PORTS=20000-20099; mkdir -p $TMPDIR $D/bin; cd $D/tree
real=$(command -v cc); fail=0
run() { local o rc; o=$(timeout 600 "$@" 2>&1 </dev/null); rc=$?; echo "rc=$rc $*"; [ $rc = 0 ] || { fail=1; echo "$o" | tail -5 | cut -c1-250; }; }
run python3 tests/test_peer_pool_deadline.py
for san in "-fsanitize=thread -g" "-fsanitize=address,undefined -fno-sanitize-recover=all -g"; do
  echo "== $san"
  CC="$real $san" TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0" UBSAN_OPTIONS=halt_on_error=1 run python3 tests/test_peer_pool_deadline.py
done
make -j8 tests/test_tcp_recv_timeout > $D/pool-build.log 2>&1; run ./tests/test_tcp_recv_timeout
echo "POOL fail=$fail"; exit $fail
