R=/data1/06/k401d
say() { echo "$*" >> $R/out; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/k401d PATH=$R/bin:$PATH EFS_EVIDENCE_PORTS=19300-19399 EFS_EVIDENCE_REUSE=1
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
git clone -q -b src/3ba0aa8a5b7f-tree $HOME/orcd/scratch/efs/efs-src.git $R/tree && cd $R/tree || stop clone
[ "$(git rev-parse --short=12 'HEAD^{tree}')" = 9a9101ed81d3 ] || stop tree
make -j16 FUSE_ROOTS=$F all efsd efs-mgmt tests/faults/efsd > $R/build.log 2>&1 || stop build
say "built efs-fuse $(sha256sum efs-fuse | cut -c1-16) faults-efsd $(sha256sum tests/faults/efsd | cut -c1-16) $(date +%T)"
git clone -q $R/tree $R/tree-rdma && cd $R/tree-rdma || stop clone2
IP=$(ip -4 -o addr show ibs1f0 | awk '{split($4,a,"/"); print a[1]}')
sed -i "s/^HOST = '127.0.0.1'/HOST = '$IP'/" tests/k33_daemons.py
git diff --stat | tail -1 | grep -q '1 file' || stop "rdma edit"
make -j16 FUSE_ROOTS=$F all efsd efs-mgmt tests/faults/efsd > $R/build-rdma.log 2>&1 || stop build-rdma
for x in tcp rdma; do
  t=tree; [ $x = rdma ] && t=tree-rdma
  ( cd $R/$t && EFS_TRANSPORT=$x EFS_RDMA_DEV=mlx5_2 timeout 1200 /usr/bin/python3 tests/test_k401_remote.py . ) > $R/log/remote-$x.log 2>&1 < /dev/null
  say "remote $x rc=$? $(tail -n 1 $R/log/remote-$x.log | cut -c1-200)"
done
cd $R/tree
for f in tests/delta_reprobe_gate.py tests/test_client_memory.py tests/test_declaration_gate_handler.py tests/test_feature_discovery_status.py tests/test_fence_read.py tests/test_fragment_attempt.py tests/test_gc_backlog_idle.py tests/test_get_integrity.py tests/test_get_pair_budget.py tests/test_get_pair_readiness.py tests/test_get_pool_budget.py tests/test_get_pool_startup.py tests/test_graph_community_labels.py tests/test_k146_unlock_refused_window.py tests/test_k171_unit_gate.py tests/test_k185_read.py tests/test_k236_shared_read_growth.py tests/test_k395_member_types.py tests/test_k401_prefetch.py tests/test_k401_stale_image.py tests/test_k414_held_status.py tests/test_k473_read_path.py tests/test_k485_errno.py tests/test_k485_late_row.py tests/test_k558_replay_close.py tests/test_live_ticket_retry.py tests/test_lookup_parent_boundary.py tests/test_node_left_refused.py tests/test_node_probe_exchange.py tests/test_not_running_reply.py tests/test_pressure_signals.py tests/test_put_phase.py tests/test_put_window_chunk.py tests/test_qualify_driver.py tests/test_rdcache_steal.py tests/test_rdma_handler_alignment.py tests/test_rdma_setup_reentry.py tests/test_read_admission.py tests/test_read_failure_admission.py tests/test_read_recorded_nodes.py tests/test_read_refs_window.py tests/test_retired_messages.py tests/test_shutdown_bounded.py tests/test_stage3_h_correlation.py tests/test_stale_pull_order.py tests/test_txn_batch_apply.py tests/test_txn_stack_frames.py tests/test_u4_flock_receipt.py tests/test_u4_xattr_receipt.py tests/test_xattr_wire.py  tests/test_make_test_recipe.py tests/test_env_inventory.py; do timeout 900 /usr/bin/python3 $f > $R/log/$(basename $f .py).log 2>&1 < /dev/null; say "unit $f rc=$?"; done
for m in tsan asan; do EFS_SAN_ONLY="$(cat $R/san-$m.txt)" EFS_SAN_LOGDIR=$R/$m timeout 3600 make FUSE_ROOTS=$F $m-check > $R/$m.log 2>&1 < /dev/null; say "$m rc=$? $(grep VERDICT $R/$m.log | tail -1)"; done
say "mounts left $(grep -c k401d /proc/mounts)"
say DONE
