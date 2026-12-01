#!/bin/bash
# k106-fcstor013-net.sh <dir> maketest|san: `make test`, or the node_cache unit tests under TSan and ASan+UBSan, inside a
# private network namespace (own loopback, same user), so nothing they start can listen on a port of the host.
if [ "$3" != inside ]; then
  exec unshare -rn sh -c "ip link set lo up && exec unshare -U --map-user=$(id -u) --map-group=$(id -g) bash $0 $1 $2 inside"
fi
D=$1; T=$D/tree; export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib TMPDIR=$D/tmp EFS_EVIDENCE_PORTS=20000-20099
mkdir -p $TMPDIR $D/bin; cd $T; echo "netns: $(ip -br addr | tr -s ' ' | tr '\n' ' ') uid $(id -u)"
if [ $2 = maketest ]; then
  timeout 1500 make -j8 test > $D/maketest.log 2>&1; rc=$?; echo "make test rc=$rc"
  grep -nE '\*\*\*|Traceback|AssertionError' $D/maketest.log | head -12 | cut -c1-250; exit $rc
fi
W=tests/test_node_waiter_cut.py; real=$(command -v cc); fail=0
run() { r=$(timeout 300 "$@" 2>&1); rc=$?; echo "rc=$rc ${*#python3 }"; [ $rc = 0 ] || { fail=1; echo "$r" | grep -iE 'assert|error|WARNING: ThreadSanitizer|SUMMARY' | head -6 | cut -c1-260; }; }
for san in "-fsanitize=thread -g" "-fsanitize=address,undefined -fno-sanitize-recover=all -g"; do
  echo "== $san"
  printf '#!/bin/sh\nexec %s %s "$@"\n' "$real" "$san" > $D/bin/cc; chmod +x $D/bin/cc
  for c in halted slow two noreply deadline race ticket_halted ticket_slow drop_one dial_marks dial_all_threads dial_refused dial_late dial_deadline dial_cut dial_marked dial_first dial_answered dial_answered_silent rdma; do PATH=$D/bin:$PATH CC=$D/bin/cc run python3 $W $c; done
  for t in test_node_probe_exchange test_node_reprobe test_conn_checkout_budget test_resolver_deadline; do PATH=$D/bin:$PATH CC=$D/bin/cc run python3 tests/$t.py; done
done
echo "== sanitizer_check entries"
names="member_view $(sed -n 's/^\(waiter_cut_[a-z_]*\)|.*/\1/p' tests/sanitizer_check.sh | tr '\n' ' ')"
for k in tsan asan; do EFS_SAN_ONLY="$names" timeout 900 bash tests/sanitizer_check.sh $k > $D/san-$k.log 2>&1; rc=$?; echo "$k rc=$rc"; grep VERDICT $D/san-$k.log; [ $rc = 0 ] || fail=1; done
echo "SAN fail=$fail"; exit $fail
