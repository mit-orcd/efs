#!/bin/bash
# K238/K270 merge gate: sanitizers, memcheck and a poison build on a built tree.
#   gate_san.sh TREE LOGDIR TMP     (TMP: a disk directory for builds and scratch; EFS_FUSE_PREFIX set)
# Entries that the sanitizer and leak lists do not carry are listed or built here by hand.
T=$(cd "$1" && pwd) L=$2 W=$3
mkdir -p "$L" "$W"; export TMPDIR=$W
cd "$T" || exit 2
cat > "$L/san.list" <<'EOF'
txn|tests/test_txn
txn_resolve_faults|tests/test_txn_resolve_faults
txn_retire|tests/test_txn_retire
meta_apply|tests/test_meta_apply
member_view|tests/test_member_view
get_integrity|tests/test_get_integrity.py
k263_read_pair|tests/test_read_refs_window.py
k264_rdcache|tests/test_rdcache_steal.py
k262_rw_span|tests/test_k262_rw_span.py
waiter_cut_halted|tests/test_node_waiter_cut.py halted
waiter_cut_slow|tests/test_node_waiter_cut.py slow
waiter_cut_two|tests/test_node_waiter_cut.py two
waiter_cut_noreply|tests/test_node_waiter_cut.py noreply
waiter_cut_deadline|tests/test_node_waiter_cut.py deadline
waiter_cut_race|tests/test_node_waiter_cut.py race
waiter_cut_gating|tests/test_node_waiter_cut.py gating
waiter_cut_rdma|tests/test_node_waiter_cut.py rdma
read_sites_getchunks|tests/test_k114_read_sites.py getchunks
read_sites_query|tests/test_k114_read_sites.py query
read_sites_pinned|tests/test_k114_read_sites.py pinned
read_sites_report|tests/test_k114_read_sites.py report
read_sites_bounded|tests/test_k114_read_sites.py bounded
getchunks_budget|tests/test_getchunks_budget.py
store_gc|tests/test_store_gc
store_durability|tests/test_store_durability
store_overwrite|tests/test_store_overwrite
writer_routing|tests/test_writer_routing
verification_matrix|tests/test_verification_matrix
EOF
# A custom EFS_SAN_LIST runs the tree AS BUILT, so each mode gets its own tree built with the sanitizer.
for m in asan tsan; do
    c=-fsanitize=thread l=-fsanitize=thread
    [ $m = tsan ] || { c="-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic"; l=-fsanitize=address,undefined; }
    mkdir -p "$W/$m-tree" && cp -a Makefile include src deps tests scripts "$W/$m-tree/" && (
        cd "$W/$m-tree" && make -s clean > /dev/null 2>&1
        make -s -j16 EXTRA_DEFS="$c" LDFLAGS="-lpthread -lm -ldl -libverbs $l" test-bins > "$L/build-$m.log" 2>&1 &&
        nm tests/test_txn | grep -q __${m}_init && EFS_SAN_LIST=$L/san.list EFS_SAN_LOGDIR=$W/$m bash tests/sanitizer_check.sh $m > "$L/$m.log" 2>&1 )
    echo "$m rc=$?"
done

# test_rdma_message.c and the two harnesses that call cc without sanitize_env: a cc shim adds the flags.
for m in asan:"-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -march=x86-64-v3" tsan:-fsanitize=thread; do
    n=${m%%:*}; mkdir -p "$W/shim-$n"
    printf '#!/bin/sh\necho "$*" >> %s/shim-%s.log\nexec /usr/bin/cc %s "$@"\n' "$L" "$n" "${m#*:}" > "$W/shim-$n/cc"
    chmod +x "$W/shim-$n/cc"
    ( export PATH=$W/shim-$n:$PATH
      cc -std=c99 -O1 -g -Iinclude tests/test_rdma_message.c src/common/rdma_message.c -pthread -o "$W/rmsg-$n" && "$W/rmsg-$n"
      echo "rdma_message $n rc=$?"
      for t in test_rdma_reply_budget test_get_pair_readiness; do python3 tests/$t.py; echo "$t $n rc=$?"; done ) > "$L/hand-$n.log" 2>&1
done

EFS_LEAK_ONLY="txn txn_resolve_faults txn_retire meta_apply" bash tests/leak_check.sh > "$L/leak.log" 2>&1
echo "leak rc=$?"
# leak_check.sh's py: entries take no arguments; the test_node_waiter_cut.py cases run under valgrind below.
printf '%s\n' "k263_read_pair|py:tests/test_read_refs_window.py" "k264_rdcache|py:tests/test_rdcache_steal.py" > "$L/leak.list"
EFS_LEAK_LIST=$L/leak.list bash tests/leak_check.sh > "$L/leak-client.log" 2>&1
echo "leak-client rc=$?"
VG="valgrind --leak-check=full --error-exitcode=9 --errors-for-leak-kinds=definite"
cc -std=c99 -O1 -g -march=x86-64-v3 -Iinclude tests/test_rdma_message.c src/common/rdma_message.c -pthread -o "$W/rmsg-vg" \
    && $VG "$W/rmsg-vg" > "$L/vg-rmsg.log" 2>&1; echo "memcheck rdma_message rc=$?"
for t in test_rdma_reply_budget test_get_pair_readiness; do
    $VG --trace-children=yes --trace-children-skip='*/cc,*/gcc,*cc1,*collect2,*/as,*/ld' \
        python3 tests/$t.py > "$L/vg-$t.log" 2>&1
    echo "memcheck $t rc=$?"
done

for case in rdma race; do
    $VG --trace-children=yes --trace-children-skip='*/cc,*/gcc,*cc1,*collect2,*/as,*/ld' \
        python3 tests/test_node_waiter_cut.py $case > "$L/vg-waiter_cut_$case.log" 2>&1
    echo "memcheck waiter_cut $case rc=$?"
done

# test_get_integrity.py links libefs.a: valgrind stops (SIGILL) on the -march=native one, so build a baseline-ISA copy.
mkdir -p "$W/vg" && cp -a Makefile include src deps tests "$W/vg/" && ( cd "$W/vg" && make clean > /dev/null 2>&1
    make -s -j16 EXTRA_DEFS=-march=x86-64-v3 libefs.a > "$L/vg-libefs.log" 2>&1 &&
    EFS_LEAK_WRAP="$VG --log-file=$L/vg-get_integrity.valgrind" CC="cc -march=x86-64-v3" \
        python3 tests/test_get_integrity.py > "$L/vg-get_integrity.log" 2>&1 )
echo "memcheck get_integrity rc=$?"

# K238: the unzeroed part of the RESOLVE accumulator filled with 0xA5.
mkdir -p "$W/poison" && cp -a Makefile include src deps tests "$W/poison/" && cd "$W/poison" \
    && make clean > /dev/null 2>&1; make -s -j16 EXTRA_DEFS=-DEFS_TEST_POISON_RES_ACC tests/test_txn tests/test_txn_resolve_faults \
    tests/test_txn_retire tests/test_meta_apply tests/test_sim > "$L/poison-build.log" 2>&1
for t in test_txn test_txn_resolve_faults test_txn_retire test_meta_apply test_sim; do
    ./tests/$t > "$L/poison-$t.log" 2>&1; echo "poison $t rc=$?"
done
echo SAN-DONE
