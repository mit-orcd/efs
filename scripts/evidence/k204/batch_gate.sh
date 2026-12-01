# batch_gate.sh N: build /tmp/efs-k204-N/after from the base tarball plus in/after.patch.gz, run make test, the
# sanitizer harnesses named in in/units.txt (here batch_gate_units.txt) and the commands of in/mounted.txt (here
# batch_gate_mounted.txt). Every command runs in a private network
# namespace (loopback only) under the user's own id, so no listener touches the host's ports.
n=$1; R=/tmp/efs-k204-$n; D=$R/fuse; O=$R/gate.txt
mkdir -p $D/lib64/pkgconfig $R/tmp $R/after
cp -a $HOME/efs-deps/libfuse/include $D/; cp -a $HOME/efs-deps/libfuse/lib64/libfuse3.so* $D/lib64/
sed "s|^prefix=.*|prefix=$D|; s|^libdir=.*|libdir=\${prefix}/lib64|" $HOME/efs-deps/libfuse/lib64/pkgconfig/fuse3.pc > $D/lib64/pkgconfig/fuse3.pc
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64 TMPDIR=$R/tmp
if [ ! -x $R/after/efs-fuse ]; then
  tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $R/after && cd $R/after || { echo "unpack failed" >> $O; echo DONE >> $O; exit 1; }
  zcat $R/in/after.patch.gz | git apply --binary -p1 || { echo "apply failed" >> $O; echo DONE >> $O; exit 1; }
fi
cd $R/after
make -j20 all tests/faults/efsd libefs.a > $R/build.log 2>&1 || { echo "build failed" >> $O; echo DONE >> $O; exit 1; }
echo "built: faults efsd $(sha256sum tests/faults/efsd | cut -c1-16) efs-fuse $(sha256sum efs-fuse | cut -c1-16) raft_host.c $(sha256sum src/server/raft_host.c | cut -c1-16) warnings $(grep -c 'warning:' $R/build.log)" >> $O
[ "$2" = build ] && exit 0
u=$(id -u); g=$(id -g)
private() { unshare -rn sh -c 'ip link set lo up && u=$1 g=$2 && shift 2 && exec unshare --map-user=$u --map-group=$g -- "$@"' sh $u $g "$@"; }
ns() { unshare -rnm sh -c 'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec "$@"' sh "$@"; }
run() { n=$1; shift; s=$(date +%s); private "$@" > $R/log-$n 2>&1; rc=$?; echo "$n rc=$rc $(($(date +%s)-s))s $*" >> $O; }
# make test mounts FUSE: that needs the namespace's root and its own mount namespace
s=$(date +%s); unshare -rnm sh -c 'ip link set lo up && mount -t tmpfs none /dev/infiniband && exec make -j16 test' > $R/log-make-test 2>&1; echo "make-test rc=$? $(($(date +%s)-s))s make -j16 test (root namespace, no IB devices)" >> $O
[ "$2" = maketest ] && { echo DONE-MAKETEST >> $O; exit 0; }
s=$(date +%s); EFS_SAN_ONLY=apply_ring private timeout 1200 bash tests/sanitizer_check.sh tsan > $R/log-san-tsan 2>&1; echo "san-tsan rc=$? $(($(date +%s)-s))s $(grep -E '^(PASS|FAIL|VERDICT)' $R/log-san-tsan | tr '\n' ' ')" >> $O
for t in $(cat $R/in/units.txt); do
  run asan-$t env CC="gcc -g -fsanitize=address,undefined -fno-sanitize-recover=all" timeout 600 python3 tests/$t.py
  run tsan-$t env CC="gcc -g -fsanitize=thread" timeout 600 python3 tests/$t.py
done
run stack-frames timeout 600 python3 tests/test_txn_stack_frames.py
s=$(date +%s); EFS_SAN_ONLY=k204_pin_finish_live ns timeout -k 30 1800 bash tests/sanitizer_check.sh tsan > $R/log-san-tsan-pin 2>&1; echo "san-tsan-pin rc=$? $(($(date +%s)-s))s $(grep -E "^(PASS|FAIL|VERDICT)" $R/log-san-tsan-pin | tr "\n" " ")" >> $O
i=0
while read -r line; do i=$((i+1)); s=$(date +%s); ns timeout -k 30 900 sh -c "$line" > $R/log-m$i 2>&1; echo "m$i rc=$? $(($(date +%s)-s))s $line" >> $O; done < $R/in/mounted.txt
echo DONE >> $O
