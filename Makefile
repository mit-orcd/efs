.DEFAULT_GOAL := all

CC = gcc
# -g keeps symbols for `perf report`; -fno-omit-frame-pointer improves stack
# unwinding under --perf. Both are cheap at -O3.
# Always tune for the build host (compile on the same arch you run on).
# Build id: nodes refuse to cluster across different builds (see HELLO gate).
# Deployment passes an already-verified source identity. Do not rescan its
# filtered remote checkout (including large result artifacts) in that case.
ifndef EFS_GIT_ID
EFS_GIT_ID := $(shell git rev-parse --short=12 HEAD 2>/dev/null || echo unknown)
ifneq ($(shell git status --porcelain 2>/dev/null | head -1),)
EFS_GIT_ID := $(EFS_GIT_ID)-dirty
endif
endif
# Human-facing version string (efs/version.h --version, startup logs, the
# VERSION wire op). Informational only; EFS_BUILD_ID above stays the gate.
ifndef EFS_GIT_DESCRIBE
EFS_GIT_DESCRIBE := $(shell git describe --tags --match 'v*' --always --dirty 2>/dev/null || echo unknown)
endif
ifndef EFS_GIT_BRANCH
EFS_GIT_BRANCH   := $(shell git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
endif
ifndef EFS_BUILD_TIME
EFS_BUILD_TIME   := $(shell date -u +%Y-%m-%dT%H:%M:%SZ)
endif
CFLAGS = -O3 -g -fno-omit-frame-pointer -march=native -mtune=native \
         -std=c99 -Wall -Wextra -D_GNU_SOURCE \
         -Wno-stringop-truncation -Wno-format-truncation \
         -DEFS_BUILD_ID='"$(EFS_GIT_ID)"' \
         -DEFS_VERSION='"$(EFS_GIT_DESCRIBE)"' \
         -DEFS_GIT_BRANCH='"$(EFS_GIT_BRANCH)"' \
         -DEFS_BUILD_TIME='"$(EFS_BUILD_TIME)"' $(EXTRA_DEFS)
ifeq ($(EFS_FAULTS),1)
CFLAGS += -DEFS_FAULTS=1
else
# K171: a watch left on a leaving wait record is logged and unlinked (progress.c);
# fault builds and the unit tests abort on it.
CFLAGS += -DEFS_WATCH_LEAK_ABORT=0
endif
# Separate instrumentation-only build; never enable in normal acceptance.
ifeq ($(EFS_PUT_PHASE_DIAGNOSTICS),1)
CFLAGS += -DEFS_PUT_PHASE_DIAGNOSTICS=1
endif

ifeq ($(EFS_MEMCHECK),1)
CFLAGS += -DEFS_MEMCHECK=1
endif
INCLUDES = -Iinclude -Isrc/common -Ideps/blake3

LDFLAGS = -lpthread -lm -ldl -libverbs

COMMON_DIR = src/common
BLAKE3_DIR = deps/blake3

# ISA kernels. Each x86 file is compiled with its own -m flag so a Zen2
# -march=native build can still include the AVX-512 object. aarch64 uses
# the NEON kernel (baseline; no extra -m). Anywhere else, dispatch falls
# through to the portable kernel.
CC_TARGET := $(shell $(CC) -dumpmachine 2>/dev/null || uname -m)
ifneq (,$(filter aarch64% arm64%,$(CC_TARGET)))
BLAKE3_ARCH_SRCS = $(BLAKE3_DIR)/blake3_neon.c
else ifneq (,$(filter x86_64% i386% i686% amd64%,$(CC_TARGET)))
BLAKE3_ARCH_SRCS = $(BLAKE3_DIR)/blake3_sse2.c \
              $(BLAKE3_DIR)/blake3_sse41.c \
              $(BLAKE3_DIR)/blake3_avx2.c \
              $(BLAKE3_DIR)/blake3_avx512.c
else
BLAKE3_ARCH_SRCS =
endif

# src/meta/meta_apply/: one file per area (src/meta/meta_apply/README.md).
META_APPLY_SRCS = src/meta/meta_apply/rows.c \
                  src/meta/meta_apply/lookup.c \
                  src/meta/meta_apply/init.c \
                  src/meta/meta_apply/create.c \
                  src/meta/meta_apply/xattr.c \
                  src/meta/meta_apply/namespace.c \
                  src/meta/meta_apply/readdir.c \
                  src/meta/meta_apply/reclaim.c \
                  src/meta/meta_apply/gc.c \
                  src/meta/meta_apply/publish.c \
                  src/meta/meta_apply/pub_stage.c \
                  src/meta/meta_apply/lanes.c \
                  src/meta/meta_apply/mtime.c \
                  src/meta/meta_apply/pins.c \
                  src/meta/meta_apply/sweep.c \
                  src/meta/meta_apply/attr.c \
                  src/meta/meta_apply/append.c \
                  src/meta/meta_apply/chunk.c \
                  src/meta/meta_apply/check.c \
                  src/meta/meta_apply/pack.c \
                  src/meta/meta_apply/tsweep.c

COMMON_SRCS = src/meta/append_plan.c $(COMMON_DIR)/publication.c \
              $(COMMON_DIR)/common.c $(COMMON_DIR)/frag_record.c $(COMMON_DIR)/packed_segment.c $(COMMON_DIR)/pack_ledger.c $(COMMON_DIR)/packed_reader.c \
              $(COMMON_DIR)/log_ts.c \
              $(COMMON_DIR)/telemetry.c $(COMMON_DIR)/metrics.c \
              $(COMMON_DIR)/batch_obs.c \
              $(COMMON_DIR)/version.c $(COMMON_DIR)/settings.c \
              $(COMMON_DIR)/protocol.c $(COMMON_DIR)/record_decode.c \
              $(COMMON_DIR)/request_receipt.c \
              src/wire/wire.c \
              src/data/erasure.c \
              src/data/store_mem.c \
              src/data/transport_loop.c \
              src/data/transport_conn.c \
              src/kv/kv_mem.c \
              src/kv/kv_key.c \
              src/kv/kv_lsm.c \
              src/kv/kv_compact.c \
              src/kv/kv_wal.c \
              src/kv/kv_seg.c \
              src/kv/kv_snap.c \
              src/meta/query_catalog.c src/meta/query_disk.c src/meta/query_policy.c src/meta/expiry.c \
              src/meta/name_index.c \
              src/meta/metadata.c \
              $(META_APPLY_SRCS) src/meta/pack_mapping.c \
              src/meta/txn.c \
              src/meta/delegation.c \
              src/meta/session.c \
              src/meta/put_ticket.c src/meta/put_orphan.c \
              src/meta/lock.c \
              src/meta/dir_layout.c \
              src/meta/dir_spread.c \
              src/sim/opid.c \
              src/raft/raft.c \
              src/raft/raft_mem.c \
              src/raft/raft_disk.c \
              src/raft/raft_log.c \
              $(COMMON_DIR)/placement.c $(COMMON_DIR)/membership.c $(COMMON_DIR)/member_view.c \
              $(COMMON_DIR)/session_revoke.c \
              $(COMMON_DIR)/checksum.c \
              $(COMMON_DIR)/network.c \
              $(COMMON_DIR)/rdma.c \
              $(COMMON_DIR)/rdma_message.c \
              $(BLAKE3_DIR)/blake3.c \
              $(BLAKE3_DIR)/blake3_portable.c \
              $(BLAKE3_DIR)/blake3_dispatch.c \
              $(BLAKE3_ARCH_SRCS) \
              src/client/client.c \
              src/client/ops.c \
              src/client/read.c \
              src/client/write.c \
              src/client/degraded_reason.c \
              src/client/bufpool.c src/client/writer_state.c src/client/put_ticket_owner.c src/client/stop_phase.c src/client/data_commit.c src/client/put_window.c src/client/put_phase.c src/client/progress.c src/client/rw_span.c \
              src/client/inode_rpc.c \
              src/client/stage_evict.c \
              src/client/node_cache.c

COMMON_OBJS = $(COMMON_SRCS:.c=.o)
LIB = libefs.a

TEST_SRCS = tests/test_buf_memory_limit.c tests/test_telemetry.c tests/test_rdma_segmented.c tests/test_expiry.c tests/test_query_policy.c tests/test_query_refresh.c tests/test_txn_resolve_faults.c tests/test_txn_retire.c tests/test_pub_stage.c tests/test_k208_old_epoch_set.c tests/test_k211_pin_claim.c tests/test_namespace_session.c tests/test_query_catalog.c tests/test_name_index.c tests/test_append_transaction.c tests/test_append_cleanup.c tests/test_store_durability.c tests/test_append_receipt.c tests/test_put_ticket.c tests/test_k122_late_report.c tests/test_put_orphan.c tests/test_store_gc.c tests/test_k340_first_write.c tests/test_reclaim.c tests/test_bench_latency.c tests/test_store_overwrite.c tests/test_writer_routing.c tests/test_kv_snapshot_tail.c tests/test_kv_seg_index.c tests/test_kv_seg_bloom.c tests/test_kv_lsm_concurrent.c tests/test_kv_block_hash.c tests/test_mtime_barrier.c tests/test_publication_session.c tests/test_publication_ack.c tests/test_publication_recovery.c tests/test_lane_bootstrap_recovery.c tests/test_fence_view.c tests/test_reply_buffers.c tests/test_bufpool.c tests/test_erasure.c tests/test_placement.c tests/test_rdma_xprt.c tests/test_wire.c tests/test_declaration_gate.c tests/test_k398_late_join.c tests/test_data.c tests/test_kv.c tests/test_kv_lsm.c tests/test_raft_store.c tests/test_meta_apply.c tests/test_raft.c tests/test_follower_bound.c tests/test_sim.c tests/test_txn.c tests/test_session.c tests/test_lock.c tests/test_stage_evict.c tests/test_hardlink_alias.c tests/test_conn_fd.c tests/test_query_disk.c tests/test_query_delta.c tests/test_query_disk_io.c tests/test_verification_matrix.c
TEST_BINS = tests/test_buf_memory_limit tests/test_telemetry tests/test_rdma_segmented tests/test_expiry tests/test_query_policy tests/test_query_refresh tests/test_txn_resolve_faults tests/test_txn_retire tests/test_pub_stage tests/test_k208_old_epoch_set tests/test_k211_pin_claim tests/test_namespace_session tests/test_query_catalog tests/test_name_index tests/test_append_transaction tests/test_append_cleanup tests/test_store_durability tests/test_append_receipt tests/test_put_ticket tests/test_k122_late_report tests/test_put_orphan tests/test_store_gc tests/test_k340_first_write tests/test_reclaim tests/test_bench_latency tests/test_store_overwrite tests/test_writer_routing tests/test_kv_snapshot_tail tests/test_kv_seg_index tests/test_kv_seg_bloom tests/test_kv_lsm_concurrent tests/test_kv_block_hash tests/test_mtime_barrier tests/test_publication_session tests/test_publication_ack tests/test_publication_recovery tests/test_lane_bootstrap_recovery tests/test_fence_view tests/test_reply_buffers tests/test_bufpool tests/test_erasure tests/test_placement tests/test_rdma_xprt tests/test_wire tests/test_declaration_gate tests/test_k398_late_join tests/test_data tests/test_kv tests/test_kv_lsm tests/test_raft_store tests/test_meta_apply tests/test_raft tests/test_follower_bound tests/test_sim tests/test_txn tests/test_session tests/test_lock tests/test_stage_evict tests/test_hardlink_alias tests/test_conn_fd tests/test_query_disk tests/test_query_delta tests/test_query_disk_io tests/test_verification_matrix
TEST_SRCS += tests/test_k393_why.c
TEST_BINS += tests/test_k393_why
TEST_SRCS += tests/test_iostats_snapshot.c
TEST_SRCS += tests/test_k393_clock_writer.c tests/test_k393_clock_peer.c
TEST_BINS += tests/test_iostats_snapshot
TEST_BINS += tests/test_k393_clock_writer tests/test_k393_clock_peer
TEST_SRCS += tests/test_k462_drive_spread.c
TEST_BINS += tests/test_k462_drive_spread
TEST_SRCS += tests/test_k355_delete_root.c
TEST_SRCS += tests/test_k505_read_root.c
TEST_SRCS += tests/test_k391_restart_upload.c
TEST_BINS += tests/test_k355_delete_root
TEST_BINS += tests/test_k505_read_root
TEST_BINS += tests/test_k391_restart_upload
TEST_SRCS += tests/test_k592_fragment_longer.c
TEST_BINS += tests/test_k592_fragment_longer
TEST_SRCS += tests/test_k677_fragment_read_error.c
TEST_BINS += tests/test_k677_fragment_read_error
TEST_SRCS += tests/test_tcp_counts.c
TEST_BINS += tests/test_tcp_counts
TEST_SRCS += tests/test_tcp_recv_timeout.c
TEST_BINS += tests/test_tcp_recv_timeout
TEST_SRCS += tests/test_kv_reader_gate.c
TEST_SRCS += tests/test_shared_primitives.c
TEST_BINS += tests/test_shared_primitives
TEST_SRCS += tests/test_membership.c
TEST_BINS += tests/test_membership
TEST_SRCS += tests/test_d173_identity.c
TEST_BINS += tests/test_d173_identity
TEST_SRCS += tests/test_d173_data_gate.c
TEST_BINS += tests/test_d173_data_gate
TEST_SRCS += tests/test_d173_delegation.c
TEST_BINS += tests/test_d173_delegation
TEST_SRCS += tests/test_d173_discovery_mode.c
TEST_BINS += tests/test_d173_discovery_mode
TEST_SRCS += tests/test_d173_tool_refusal.c
TEST_BINS += tests/test_d173_tool_refusal
TEST_SRCS += tests/test_d173_hello.c
TEST_BINS += tests/test_d173_hello
TEST_SRCS += tests/test_d173_wire.c tests/test_compact_inode.c
TEST_BINS += tests/test_d173_wire tests/test_compact_inode
TEST_SRCS += tests/test_member_view.c
TEST_BINS += tests/test_member_view
TEST_SRCS += tests/test_directory_sync_group.c
TEST_SRCS += tests/test_fragment_layout.c
TEST_BINS += tests/test_fragment_layout
TEST_SRCS += tests/test_b_geometry.c tests/test_frag_record.c tests/test_small_segment.c tests/test_packed_segment.c tests/test_pack_ledger.c tests/test_pack_ledger_recovery.c tests/test_pack_switch.c tests/test_pack_candidate_alive.c tests/test_packed_reader.c tests/test_pack_validate_once.c tests/test_segment_reply.c tests/test_child_vec_index.c tests/test_sum_sizes.c
TEST_BINS += tests/test_b_geometry tests/test_frag_record tests/test_small_segment tests/test_packed_segment tests/test_pack_ledger tests/test_pack_ledger_recovery tests/test_pack_switch tests/test_pack_candidate_alive tests/test_packed_reader tests/test_pack_validate_once tests/test_segment_reply tests/test_child_vec_index tests/test_sum_sizes
TEST_BINS += tests/test_directory_sync_group
TEST_SRCS += tests/test_kv_insertion_buffer.c tests/test_session_owned_capture.c
TEST_BINS += tests/test_kv_insertion_buffer tests/test_session_owned_capture
TEST_SRCS += tests/test_session_fence_guard.c
TEST_BINS += tests/test_session_fence_guard
TEST_SRCS += tests/test_retained_namespace_audit.c
TEST_BINS += tests/test_retained_namespace_audit

TEST_BINS += tests/test_kv_reader_gate
TEST_BINS += tests/test_k005_unregistered_units
TEST_SRCS += tests/test_append_interleave.c
TEST_BINS += tests/test_append_interleave
TEST_SRCS += tests/test_crc32.c tests/test_kv_seg_stdio.c tests/test_kv_compact_manifest_view.c tests/test_kv_snap_import.c tests/test_kv_manifest_order.c tests/test_kv_fold_reopen.c tests/test_kv_manifest_open.c tests/test_kv_seg_open_errno.c tests/test_k580_flush_error.c tests/test_k503_export_memory.c tests/test_k503_merge.c
TEST_SRCS += tests/test_wb_interface.c tests/test_open_interface.c tests/test_find_res_interface.c tests/test_put_window_interface.c tests/test_group_view.c tests/test_read_proof.c tests/test_append_queue.c
TEST_BINS += tests/test_wb_interface tests/test_open_interface tests/test_find_res_interface tests/test_put_window_interface tests/test_group_view tests/test_read_proof tests/test_append_queue
TEST_BINS += tests/test_wal_failed_halt
TEST_BINS += tests/test_wal_failed_three
TEST_BINS += tests/test_crc32 tests/test_kv_seg_stdio tests/test_kv_compact_manifest_view tests/test_kv_snap_import tests/test_kv_manifest_order tests/test_kv_fold_reopen tests/test_kv_manifest_open tests/test_kv_seg_open_errno tests/test_k503_export_memory tests/test_k503_merge tests/test_k507_damaged_apply tests/test_k580_flush_error
TEST_BINS += tests/test_snap_import_host tests/test_snap_import_pump tests/test_k664_import_stamp
TEST_BINS += tests/test_k591_rec_mark_order
TEST_BINS += tests/test_snap_cut_unsynced
TEST_SRCS += tests/test_k637_unlink_rollup.c
TEST_BINS += tests/test_k637_unlink_rollup
TEST_BINS += tests/test_snap_offered_unsynced
TEST_BINS += tests/test_k176_full_verdict

SERVER_SRCS = src/server/put_fence.c src/server/put_upload.c src/server/put_orphan.c src/server/efsd.c src/server/store.c src/server/store_nvme.c src/server/storage_roots.c \
              src/server/handler.c \
              src/server/cluster.c src/server/meta_rejoin.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c \
              src/server/peer_pool.c src/server/writer.c \
              src/server/iostats.c src/server/thread.c \
              src/server/raft_host.c src/server/append_queue.c src/server/group_view.c src/server/read_proof.c src/server/reclaim.c src/server/segment_store.c src/server/segment_rebuild.c \
              src/server/packer.c src/server/member_store.c src/server/discovery.c src/server/kv_rebuild.c \
              src/server/recovery.c
SERVER_OBJS = $(SERVER_SRCS:.c=.o)

CLIENT_SRCS = src/client/efs_fuse/support.c \
              src/client/efs_fuse/find_res.c \
              src/client/efs_fuse/getattr.c \
              src/client/efs_fuse/delegation.c \
              src/client/efs_fuse/open.c \
              src/client/efs_fuse/writeback.c \
              src/client/efs_fuse/append.c \
              src/client/efs_fuse/write.c \
              src/client/efs_fuse/namespace.c \
              src/client/efs_fuse/release.c \
              src/client/efs_fuse/plock_init.c \
              src/client/efs_fuse/lookup.c \
              src/client/efs_fuse/ll_run.c \
              src/client/efs_fuse/main.c
CLIENT_OBJS = $(CLIENT_SRCS:.c=.o)

# Simulator objects embed public Raft/KV layouts too. Keep them on the same
# header/build boundary as the library, including newly added sim modules.
SIM_OBJS = $(patsubst %.c,%.o,$(wildcard src/sim/sim*.c))
$(SIM_OBJS): $(wildcard include/efs/*.h) src/sim/sim_internal.h .build_id.stamp

BENCH_CLIENT_SRC = src/client/efs_bench.c src/bench/bench_local.c src/bench/blake3_bench.c src/bench/io_bench.c src/bench/storage_principles.c
# Reuse production storage/writer code without linking daemon/network startup.
# Separate sectioned objects let the linker discard unrelated server functions.
BENCH_STORE_OBJS = src/bench/store.o src/bench/cluster_nodes.o src/bench/meta_nodes.o src/bench/store_nvme.o src/bench/storage_roots.o \
                   src/bench/writer.o src/bench/iostats.o src/bench/thread.o src/bench/reclaim.o
src/bench/%.o: src/server/%.c .build_id.stamp
	$(CC) $(CFLAGS) $(INCLUDES) -DEFS_BENCH_BUILD -ffunction-sections -fdata-sections -c -o $@ $<

BENCH_CLIENT_OBJ = $(BENCH_CLIENT_SRC:.c=.o)
src/bench/bench_local.o src/bench/io_bench.o: src/bench/perf_control.h
src/bench/bench_local.o: src/bench/latency.h
src/bench/storage_principles.o: src/bench/storage_principles.h src/bench/perf_control.h src/bench/latency.h
src/client/efs_bench.o: src/bench/storage_principles.h

$(BENCH_CLIENT_OBJ): src/bench/bench_local.h src/bench/blake3_bench.h src/bench/io_bench.h
$(SERVER_OBJS) $(BENCH_STORE_OBJS) src/bench/bench_local.o: src/server/server_internal.h

MGMT_SRC = src/mgmt/efs_mgmt.c
MGMT_OBJ = $(MGMT_SRC:.c=.o)


# fuse3 is always one exact libfuse, the version in scripts/deps/libfuse.version, built once
# per host by scripts/deploy-libfuse.sh into /data1/efs/libfuse/<version> (the fcstor NFS
# home: ~/efs/libfuse/<version>) and found there by itself; or EFS_FUSE_PREFIX=<dir>. Never
# the system fuse3, and no tree builds its own copy. LIBFUSE_VERSION=3.X.Y changes the
# version only when given explicitly. docs/how-it-works/libfuse.md.
LIBFUSE_VERSION ?= $(shell cat scripts/deps/libfuse.version)
LIBFUSE_VERSION := $(LIBFUSE_VERSION)
FUSE_ROOTS ?= /data1/efs/libfuse $(HOME)/efs/libfuse
FUSE_FIXED := $(firstword $(foreach r,$(FUSE_ROOTS),$(if $(wildcard $(r)/$(LIBFUSE_VERSION)/lib/pkgconfig/fuse3.pc),$(r)/$(LIBFUSE_VERSION))) $(firstword $(FUSE_ROOTS))/$(LIBFUSE_VERSION))
ifeq ($(origin EFS_FUSE_PREFIX),undefined)
EFS_FUSE_PREFIX := $(FUSE_FIXED)
endif
ifeq ($(strip $(EFS_FUSE_PREFIX)),)
$(error EFS_FUSE_PREFIX is empty: efs never builds against the system fuse3. Unset it to use $(FUSE_FIXED), or name a directory holding libfuse $(LIBFUSE_VERSION))
endif
# fuse3 comes from <prefix>/lib64 or <prefix>/lib, with an rpath to it. Make < 4.4 does not
# export to $(shell), so the path is passed there inline.
# LD_LIBRARY_PATH reaches recipes for tests that build their own fuse3 binary.
export PKG_CONFIG_PATH := $(EFS_FUSE_PREFIX)/lib64/pkgconfig:$(EFS_FUSE_PREFIX)/lib/pkgconfig$(if $(PKG_CONFIG_PATH),:$(PKG_CONFIG_PATH))
export LD_LIBRARY_PATH := $(EFS_FUSE_PREFIX)/lib64:$(EFS_FUSE_PREFIX)/lib$(if $(LD_LIBRARY_PATH),:$(LD_LIBRARY_PATH))
# The version in the prefix's own fuse3.pc: pkg-config would fall through to the system's.
FUSE_HAVE = $(shell cat '$(EFS_FUSE_PREFIX)/lib64/pkgconfig/fuse3.pc' '$(EFS_FUSE_PREFIX)/lib/pkgconfig/fuse3.pc' 2>/dev/null | sed -n 's/^Version: *//p' | head -n 1)
# Refuses a prefix without fuse3.pc or with another version. Not under make -n (a dry run
# builds nothing, and the Mac has no libfuse).
FUSE_CHECK = $(if $(findstring n,$(firstword -$(MAKEFLAGS))),,$(if $(filter $(LIBFUSE_VERSION),$(FUSE_HAVE)),,$(error efs needs libfuse $(LIBFUSE_VERSION), but $(EFS_FUSE_PREFIX) holds $(or $(FUSE_HAVE),no fuse3.pc); on this host run: scripts/deploy-libfuse.sh (docs/how-it-works/libfuse.md))))
# Recursive: read when a recipe runs, after a fresh tree built its prefix.
FUSE_CFLAGS = $(FUSE_CHECK)$(shell PKG_CONFIG_PATH='$(PKG_CONFIG_PATH)' pkg-config --cflags fuse3 2>/dev/null)
FUSE_LIBS = $(shell PKG_CONFIG_PATH='$(PKG_CONFIG_PATH)' pkg-config --libs fuse3 2>/dev/null)
# The local root first, so a binary built over the shared fcstor home still loads the local copy (never NFS).
FUSE_LIBS += -Wl,-rpath,/data1/efs/libfuse/$(LIBFUSE_VERSION)/lib -Wl,-rpath,$(EFS_FUSE_PREFIX)/lib

BLAKE3_OBJS = $(BLAKE3_DIR)/blake3.o \
              $(BLAKE3_DIR)/blake3_portable.o \
              $(BLAKE3_DIR)/blake3_dispatch.o \
              $(BLAKE3_ARCH_SRCS:.c=.o)

.PHONY: all clean tests test check leak-check test-client-memory docs-check blake3-bench FORCE

.PHONY: test-fence-read test-fence-view test-lookup-walk test-fold-observation test-create-errors test-report-pressure
test-report-pressure:
	python3 tests/test_report_pressure.py
	python3 tests/test_k171_report_wait.py
	python3 tests/test_k171_setattr_wait.py
	python3 tests/test_k410_setattr_busy.py
	python3 tests/test_k518_opid_admission.py
	python3 tests/test_k518_lock_window.py
	python3 tests/test_k465_read_cap.py
	python3 tests/test_k171_fixture_barrier.py
	python3 tests/test_report_resolved_retry.py
	python3 tests/test_k171_held_unit_deadline.py
	python3 tests/test_k171_unit_gate.py
	python3 tests/test_k171_append_handoff.py
	python3 tests/test_k171_append_identity.py
	python3 tests/test_k191_owed_abandon.py
	python3 tests/test_k191_one_file.py
	python3 tests/test_k171_commit_wait.py
	python3 tests/test_put_sync_commit_roots.py
	python3 tests/test_k171_progress.py
	python3 tests/test_report_partial_verdict.py
	python3 tests/test_report_snapshot_locks.py
	python3 tests/test_report_retry_budget.py
	python3 tests/test_write_queue.py
	python3 tests/test_conn_checkout_budget.py
	python3 tests/test_k387_checkout_order.py
	python3 tests/test_k398_foreign_majority.py
	python3 tests/test_k398_fsync_fence.py
	python3 tests/test_k398_ten_store.py
	python3 tests/test_k398_reader_pass.py
	python3 tests/test_node_reprobe.py
	python3 tests/test_node_probe_exchange.py
	python3 tests/test_node_probe_exchange.py short_read
	python3 tests/test_node_probe_exchange.py wait_answer
	python3 tests/test_node_waiter_cut.py halted
	python3 tests/test_node_waiter_cut.py slow
	python3 tests/test_node_waiter_cut.py two
	python3 tests/test_node_waiter_cut.py noreply
	python3 tests/test_node_waiter_cut.py deadline
	python3 tests/test_node_waiter_cut.py race
	python3 tests/test_node_waiter_cut.py gating
	python3 tests/test_node_waiter_cut.py dial_closed
	python3 tests/test_node_waiter_cut.py dial_closed_wait
	python3 tests/test_node_waiter_cut.py dial_closed_helper_held
	python3 tests/test_node_waiter_cut.py dial_closed_says
	python3 tests/test_node_waiter_cut.py dial_closed_once
	python3 tests/test_k387_oneshot.py
	python3 tests/test_node_waiter_cut.py dial_closed_reset
	python3 tests/test_node_waiter_cut.py dial_closed_held
	python3 tests/test_node_waiter_cut.py dial_closed_dies
	python3 tests/test_node_waiter_cut.py dial_closed_silent
	python3 tests/test_node_waiter_cut.py dial_closed_two
	python3 tests/test_node_waiter_cut.py dial_closed_ends
	python3 tests/test_node_waiter_cut.py full_flush
	python3 tests/test_node_waiter_cut.py dial_kept
	python3 tests/test_node_waiter_cut.py dial_only
	python3 tests/test_k387_voter_walk.py
	python3 tests/test_k114_read_sites.py getchunks
	python3 tests/test_k114_read_sites.py query
	python3 tests/test_k114_read_sites.py pinned
	python3 tests/test_k114_read_sites.py report
	python3 tests/test_k114_read_sites.py mkdir
	python3 tests/test_k114_read_sites.py bounded
	python3 tests/test_k114_read_sites.py view
	python3 tests/test_k106_commit_cut.py
	python3 tests/test_k106_poke_wait.py
	python3 tests/test_k160_hosted_slot.py
	python3 tests/test_node_waiter_cut.py ticket_halted
	python3 tests/test_node_waiter_cut.py ticket_slow
	python3 tests/test_node_waiter_cut.py ticket_src
	python3 tests/test_node_waiter_cut.py drop_one
	python3 tests/test_node_waiter_cut.py kill_waits
	python3 tests/test_node_waiter_cut.py kill_silent
	python3 tests/test_node_waiter_cut.py dial_marks
	python3 tests/test_node_waiter_cut.py dial_all_threads
	python3 tests/test_node_waiter_cut.py dial_refused
	python3 tests/test_node_waiter_cut.py dial_late
	python3 tests/test_node_waiter_cut.py dial_deadline
	python3 tests/test_node_waiter_cut.py dial_cut
	python3 tests/test_node_waiter_cut.py dial_marked
	python3 tests/test_node_waiter_cut.py dial_first
	python3 tests/test_node_waiter_cut.py dial_answered
	python3 tests/test_node_waiter_cut.py dial_answered_silent
	python3 tests/test_node_waiter_cut.py dial_cuts_waits
	python3 tests/test_node_waiter_cut.py answers_dial
	python3 tests/test_node_waiter_cut.py answers_exchange
	python3 tests/test_node_waiter_cut.py answers_probe
	python3 tests/test_node_waiter_cut.py rdma
	python3 tests/test_report_inode_only.py
	python3 tests/test_k190_cut.py
	python3 tests/test_pack_budget.py
	python3 tests/test_pack_select.py
	python3 tests/test_pack_attempt_cost.py
	python3 tests/test_append_queue_scan.py
	python3 tests/test_record_endian.py
	python3 tests/test_kv_snap_growth.py
	python3 tests/test_query_path_linear.py
	python3 tests/test_sim_be64.py
	python3 tests/test_sim_be64_d5.py
	python3 tests/test_status_index_bounds.py
	python3 tests/test_pack_compact_schedule.py
	python3 tests/test_pack_compact_progress.py
	python3 tests/test_k471_pack_backoff.py
	python3 tests/test_pack_progress_refusal_oracle.py
	python3 tests/test_pack_base_reads.py
	python3 tests/test_net_receive_deadline.py
	python3 tests/test_fragment_attempt.py
	python3 tests/test_fragment_integrity_retention.py
	python3 tests/test_small_frame_receive.py
	python3 tests/test_net_send_deadline.py
	python3 tests/test_connect_deadline.py
	python3 tests/test_resolver_deadline.py
	python3 tests/test_rdma_reply_budget.py
	python3 tests/test_rdma_progress_ready.py
	python3 tests/test_rdma_arena.py
	python3 tests/test_rdma_gid.py
	python3 tests/test_rdma_setup_reentry.py
	python3 tests/test_rdma_handler_alignment.py
	python3 tests/test_rdma_handoff.py
	python3 tests/test_k588_pend_wakeup.py
	python3 tests/test_k279_message_pause.py
	python3 tests/test_rdma_registry_probe.py
	python3 tests/test_heartbeat_shutdown.py
	python3 tests/test_k423_band.py
	python3 tests/test_wb_worker_budget.py
	python3 tests/test_wb_drain_budget.py
	python3 tests/test_k408_wb.py
	python3 tests/test_append_flush_budget.py
	python3 tests/test_append_lock_attribution.py
	python3 tests/test_append_lock_per_inode.py
	python3 tests/test_k347_file_progress.py
	python3 tests/test_append_burst_clock.py
	python3 tests/test_append_oracle.py
	python3 tests/test_append_failover_accounting.py
	python3 tests/test_append_failover_settle.py
	python3 tests/test_append_reserve_budget.py
	python3 tests/test_append_prepared.py
	python3 tests/test_append_stage_order.py
	python3 tests/test_append_taken_back.py
	python3 tests/test_append_extent.py
	python3 tests/test_append_idle_publish.py
	python3 tests/test_k150_reader_guard.py
	python3 tests/test_k150_collect_gate.py
	python3 tests/test_k150_collector.py
	python3 tests/test_k150_sweep_refusal.py
	python3 tests/test_k150_lock_proof.py
	python3 tests/test_append_owner_guard.py
	python3 tests/test_put_pool_budget.py
	python3 tests/test_get_pool_startup.py
	python3 tests/test_get_pool_budget.py
	python3 tests/test_k604_fetch_spread.py
	python3 tests/test_k665_bucket_keep.py
	python3 tests/test_k667_interrupted_reader.py
	python3 tests/test_read_peer_order.py
	python3 tests/test_get_pair_budget.py
	python3 tests/test_get_pair_readiness.py
	python3 tests/test_put_reply_deadline.py
	python3 tests/test_k35_placement.py
	python3 tests/test_k585_replace_below_quorum.py
	python3 tests/test_put_tcp_frame.py
	python3 tests/test_put_window_deadline.py
	python3 tests/test_harness_build.py
	python3 tests/test_put_window_callers.py ok
	python3 tests/test_put_window_callers.py fail
	python3 tests/test_put_window_callers.py retired
	python3 tests/test_put_window_callers.py drain
	python3 tests/test_put_window_callers.py nomem
	python3 tests/test_put_window_callers.py fetch
	python3 tests/test_put_window_callers.py fetch_retired
	python3 tests/test_put_window_callers.py mixed
	python3 tests/test_put_window_callers.py retry
	python3 tests/test_put_window_callers.py exits
	python3 tests/test_slot_flush_node_move.py
	python3 tests/test_slot_flush_node_move.py moved_third
	python3 tests/test_flush_foreign_put_fail.py
	python3 tests/test_flush_foreign_put_fail.py I J
	python3 tests/test_flush_foreign_put_fail.py own
	python3 tests/test_write_budget.py
	python3 tests/test_append_session_admission.py
	python3 tests/test_append_session_host.py
	python3 tests/test_session_read_proof.py
	python3 tests/test_k329_resume.py
	python3 tests/test_append_host_authority.py
	python3 tests/test_append_reservation_reply.py
	python3 tests/test_k137_status_map.py
	python3 tests/test_report_orphan.py

test-create-errors: $(LIB) tests/faults/efsd
	python3 tests/test_kv_wal_faults.py
	python3 tests/test_create_errors.py
	python3 tests/test_committed_directory_stage.py
	python3 tests/test_create_retry_identity.py
	python3 tests/test_open_lease.py
	python3 tests/test_unlink_verdict.py
	python3 tests/test_gc_verdict.py
	python3 tests/test_retired_messages.py
	python3 tests/test_node_left_refused.py
	python3 tests/test_shutdown_bounded.py
	python3 tests/test_apply_unsupported.py
	python3 tests/test_k507_mixed_builds.py
	python3 tests/test_k507_import_halt.py

test-fold-observation:
	python3 tests/test_u1_owned_write.py
	python3 tests/test_u1_refusal_error.py
	python3 tests/test_fold_observation.py
	python3 tests/test_load_merge_race.py
	python3 tests/test_partial_uncond.py
	python3 tests/test_writer_fence_merge.py
	python3 tests/test_writer_view_rpc.py
	python3 tests/test_lane_writer_host.py
	python3 tests/test_lane_bootstrap_host.py
	python3 tests/test_writer_deadline.py
	python3 tests/test_truncate_admission.py
	python3 tests/test_k676_fallocate_size.py
	python3 tests/test_k526_size.py
	python3 tests/test_truncate_read_reuse.py
	python3 tests/test_truncate_prefix.py
	python3 tests/test_truncate_capture.py
	python3 tests/test_span_selection.py

test-lookup-walk:
	python3 tests/test_bench_lookup_walk.py

tests/test_fence_view: tests/test_fence_view.c include/efs/fence_view.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $<

# W159: progress-bounded applied-wait (src/server/apply_wait.h).
tests/test_apply_wait: tests/test_apply_wait.c src/server/apply_wait.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $<

.PHONY: test-apply-wait
test-apply-wait: tests/test_apply_wait
	./tests/test_apply_wait

test-fence-read:
	python3 tests/test_fence_read.py
	python3 tests/test_read_cache_reuse.py

test-fence-view: tests/test_fence_view
	./tests/test_fence_view

.PHONY: test-wb-recovery test-wb-runtime test-stop-control
test-stop-control:
	@set -e; stop_test=$$(mktemp "$${TMPDIR:-/tmp}/efs-test-stop-control.XXXXXX"); \
	trap 'rm -f "$$stop_test"' EXIT; \
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/client -pthread -o "$$stop_test" tests/test_stop_control.c; \
	"$$stop_test"
	python3 tests/test_client_stop.py
	python3 tests/test_client_ready.py
	python3 tests/test_stop_dirty_drain.py
	python3 tests/test_k90_unmount_enospc.py
	python3 tests/test_k102_removed_inode_flush.py
	python3 tests/test_b6_room_claimant.py
	python3 tests/test_fixture_interrupt.py

test-wb-runtime:
	python3 tests/test_wb_runtime.py
	python3 tests/test_k403_discard_unit.py
	python3 tests/test_k491_discard_gap.py
	python3 tests/test_k474_uncond_rule.py
	python3 tests/test_k474_base_lost_unit.py
	python3 tests/test_k474_race_unit.py
	python3 tests/test_k474_model_unit.py
	python3 tests/test_k474_nomem_unit.py
	python3 tests/test_k474_bound_unit.py
	python3 tests/test_k485_unreported_base.py
	python3 tests/test_k485_late_row.py
	python3 tests/test_stale_pull_order.py
	python3 tests/test_late_getattr.py
	python3 tests/test_k485_errno.py
	python3 tests/test_k500_base_label.py
	python3 tests/test_k508_discard_putback.py
	python3 tests/test_k508_putback_sites.py
	python3 tests/test_k508_cut_unconditional.py
	python3 tests/test_k500_stuck_whole.py
	python3 tests/test_k501_after_answer.py
	python3 tests/test_k497_superseded_stale.py
	python3 tests/test_k459_late_write_unit.py
	python3 tests/test_k459_lost_end_unit.py
	python3 tests/test_k625_older_mark.py
	python3 tests/test_k625_tell_next.py
	python3 tests/test_k625_put_gap.py
	python3 tests/test_k459_inval_unit.py
	python3 tests/test_wb_fault.py
	python3 tests/test_stale_recovery.py
	python3 tests/test_replay_fan_budget.py
	python3 tests/test_pull_deadline.py
	python3 tests/test_pull_group_boundary.py
	python3 tests/test_pull_absent_drop.py
	python3 tests/test_map_fresh_open.py
	python3 tests/test_read_ahead_boundary.py
	python3 tests/test_getchunks_budget.py
	python3 tests/test_mgmt_resync_busy.py
	python3 tests/test_mgmt_lookup_reply.py
	python3 tests/test_symlink_create_gate.py
	python3 tests/test_getchunks_collect_retry.py
	python3 tests/test_stage3_getchunks_proofs.py
	python3 tests/test_dcache_lock_distribution.py
	python3 tests/test_metadata_retry_budget.py
	python3 tests/test_inode_writer_view_budget.py
	python3 tests/test_readdir_reply_boundary.py
	python3 tests/test_u4_readdir_retry.py
	python3 tests/test_k465_long_listing.py
	python3 tests/test_k488_surrender_cut.py
	python3 tests/test_u4_setattr_receipt.py
	python3 tests/test_u4_xattr_receipt.py
	python3 tests/test_u4_hold_receipt.py
	python3 tests/test_u4_wait_owner.py
	python3 tests/test_u4_wait_wire.py
	python3 tests/test_u4_wait_join.py
	python3 tests/test_u4_wait_close.py
	python3 tests/test_u4_wait_queue.py
	python3 tests/test_u4_wait_terminal.py
	python3 tests/test_u4_flock_receipt.py
	python3 tests/test_u4_utimens_receipt.py
	python3 tests/test_report_frame_boundary.py
	python3 tests/test_pub_units.py
	python3 tests/test_k190_drain_wait.py
	python3 tests/test_report_units_fast.py
	python3 tests/test_report_forward.py
	python3 tests/test_report_zero_eof.py
	python3 tests/test_report_retry_eof.py
	python3 tests/test_k188_written_end.py
	python3 tests/test_k190_replay_busy_step.py
	python3 tests/test_k190_wave_again.py
	python3 tests/test_k231_unsized_records.py
	python3 tests/test_k201_ordered_size.py
	python3 tests/test_k194_report_resolve.py
	python3 tests/test_k211_turn.py
	python3 tests/test_k191_close_step.py
	python3 tests/test_deferred_close_route.py
	python3 tests/test_w155_receipt_table.py
	python3 tests/test_receipt_pending_pressure.py
	python3 tests/test_w155_report_resolve.py
	python3 tests/test_w155_identified_resolve.py
	python3 tests/test_report_span_base.py
	python3 tests/test_k38_stale_span_replay.py
	python3 tests/test_k558_replay_close.py
	python3 tests/test_k38_report_bound.py
	python3 tests/test_k122_report_loop.py
	python3 tests/test_k208_epoch_wait.py
	python3 tests/test_k122_flush_direct.py
	python3 tests/test_k176_parked_full.py
	python3 tests/test_k38_install_order.py
	python3 tests/test_k262_rw_span.py
	python3 tests/test_k473_read_path.py
	python3 tests/test_k38_swept_hint_live.py
	python3 tests/test_k190_swept_base_live.py
	python3 tests/test_k88_chunk_hints_live.py
	python3 tests/test_inode_pending_eof.py
	python3 tests/test_client_metadata_authority.py
	python3 tests/test_report_session_apply.py
	python3 tests/test_report_activation.py
	python3 tests/test_k547_lane.py
	python3 tests/test_report_log_coverage.py
	python3 tests/test_propose_hold_ownership.py
	python3 tests/test_host_durable_dispatch.py

test-wb-recovery:
	@set -e; wb_test=$$(mktemp "$${TMPDIR:-/tmp}/efs-test-wb-recovery.XXXXXX"); \
	trap 'rm -f "$$wb_test"' EXIT; \
	$(CC) $(CFLAGS) $(INCLUDES) -o "$$wb_test" tests/test_wb_recovery.c; \
	"$$wb_test"

.PHONY: test-client-stop
test-client-stop:
	python3 tests/test_client_stop.py
	python3 tests/test_client_ready.py
	python3 tests/test_stop_dirty_drain.py
	python3 tests/test_fixture_interrupt.py
	python3 tests/test_client_processes.py
	python3 tests/test_k177_stop_window.py

all: $(LIB) efsd efs-fuse efs-bench efs-mgmt tests

# Test programs outside TEST_BINS that test recipes run (fault daemons and
# helpers built with extra flags). They are real prerequisites of test and
# test-long, never built inside a recipe, so test-long works on its own and a
# parallel make cannot start a test before its binary exists.
TEST_SPECIAL_BINS = tests/live/k201_committed_read tests/test_read_proof_shutdown_client tests/faults/efsd tests/faults/efsd-cap128 tests/test_k88_chunk_hints tests/faults/test_follower_bound tests/faults/test_reduce_scan_unlocked tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/mapttl-client tests/faults/fullwait-client tests/nodirect_fs tests/test_put_storage_fence tests/test_put_seq_floor tests/test_put_stream_sweep tests/test_put_upload_server tests/test_put_orphan_server tests/test_data_commit tests/test_data_commit_index tests/test_k490_lost_copy tests/test_k490_member_mark tests/faults/test_kv_compact_crash tests/test_ba_delete_accounting tests/test_ba_upload_retire

# blake3-bench always relinks so a stale binary cannot linger after CPU changes.
FORCE:

# Architecture doc machine-gate (docs/how-it-works/developing.md). Python only;
# safe on the login node. It links into results/, which release trees and
# archived copies omit, so it is not part of `test` (W135): `check` runs
# both gates independently and fails if either does. It also runs
# scripts/check_doc_links.py (relative Markdown links resolve).
# Row indexes under docs/status/index/, written from docs/status/k/. docs-check compares them.
status-index:
	python3 scripts/gen_status_index.py

docs-check:
	python3 tests/test_candidate_run.py --check-plan
	python3 docs/check-architecture.py
	python3 scripts/check_include_boundary.py
	python3 scripts/check_doc_links.py
	python3 tests/test_status_index_bounds.py
	python3 scripts/gen_status_index.py --check
	python3 tests/test_gen_status_index.py
	python3 scripts/gen_ledger.py
	python3 scripts/check_guide_counts.py
	python3 scripts/check_concern_map.py docs/how-it-works/write-path-map.md src/client/write.c src/client/put_window.c
	python3 scripts/check_concern_map.py docs/how-it-works/raft-host-map.md src/server/raft_host.c src/server/group_view.c src/server/group_view.h src/server/group_view_impl.h src/server/read_proof.c src/server/read_proof.h src/server/read_proof_impl.h src/server/read_proof_host.h
	python3 scripts/evidence/do/check_entry_map.py
	python3 scripts/gen_diagnostics.py --check
	python3 scripts/check_failure_routes.py
	python3 scripts/check_put_lifecycle.py

# Developer navigation validation needs the pinned graphify environment and a
# real Git index, unlike archived Linux code-gate trees. Keep it explicit.
.PHONY: code-graph-check
code-graph-check:
	sh scripts/rebuild-code-graph.sh
	python3 tests/test_code_graph.py

# Valgrind memcheck leak gate (K26): bounded unit list, one PASS/FAIL line
# per binary and a verdict; exit 1 on any definite leak, 3 (NOTRUN) without
# valgrind. Builds its own baseline-ISA copy; see tests/leak_check.sh and
# docs/how-it-works/testing.md. Works where LeakSanitizer cannot (ptrace).
leak-check:
	EFS_GIT_ID='$(EFS_GIT_ID)' EFS_GIT_DESCRIBE='$(EFS_GIT_DESCRIBE)' \
	EFS_GIT_BRANCH='$(EFS_GIT_BRANCH)' EFS_BUILD_TIME='$(EFS_BUILD_TIME)' \
	bash tests/leak_check.sh

# F1 sanitizer gates: a copy of the tree built with ThreadSanitizer
# (tsan-check: KV, Raft store, client data commit, member view, the K36
# recovery thread, K37 rebuild, E2 revoke, W155 receipts, the D4 load) or with
# AddressSanitizer + UBSan + LeakSanitizer (asan-check: the harnesses that
# take a sanitizer switch, the parsers and decoders, the daemons). One
# PASS/FAIL line per entry and a verdict; exit 1 on any report, 3 (NOTRUN)
# without the runtime. See tests/sanitizer_check.sh and docs/how-it-works/testing.md.
.PHONY: tsan-check asan-check sanitize-check
tsan-check:
	bash tests/sanitizer_check.sh tsan
asan-check:
	bash tests/sanitizer_check.sh asan
sanitize-check:
	@rc=0; $(MAKE) tsan-check || rc=1; $(MAKE) asan-check || rc=1; exit $$rc

check:
	@rc=0; $(MAKE) test-all || rc=1; $(MAKE) docs-check || rc=1; $(MAKE) leak-check || rc=1; exit $$rc

# Everything any test needs, built in one parallel make before tests start
# (scripts/make_test_summary.sh).
.PHONY: test-bins
test-bins: all $(TEST_SPECIAL_BINS) decoder-bins tests/test_apply_wait tests/test_k543_lastkey_fault tests/test_k543_overlap_line \
	tests/test_k506_wrap_len tests/test_k506_wrap_compact tests/test_k506_lastkey_fault \
	tests/test_k507_apply_read tests/test_k507_apply_compact tests/test_k507_apply_time tests/test_k549_pair_merge tests/test_k507_key_length efs-kv-bench

# make test: the fast, CPU-bound unit suite for every edit (each command well
# under a second; about a minute in all). Slow tests belong in test-long.
test: all $(TEST_SPECIAL_BINS) decoder-bins
	python3 tests/test_k548_rebuild_named.py
	python3 tests/test_d253_formation_complete.py
	python3 tests/test_d253_inspect.py
	python3 tests/test_d253_bench_lat.py
	python3 tests/test_applied_checkpoint_processes.py
	python3 tests/test_applied_checkpoint_oracle.py
	python3 tests/test_k566_perror_export.py
	./tests/test_telemetry
	./tests/test_k176_full_verdict
	python3 tests/test_k176_full_ask.py
	python3 tests/test_k176_flush_park.py
	python3 tests/test_d53_failed_piece.py
	python3 tests/test_k171_reclaim_count.py
	python3 tests/test_k236_own_offer_stat.py
	python3 tests/test_k236_shared_read_growth.py
	python3 tests/test_k236_shared_read_growth.py old
	python3 tests/test_b6_log_accounting.py
	python3 tests/test_b6_full_oracle.py
	python3 tests/test_decoder_inputs.py
	python3 tests/test_k37_events.py
	python3 tests/test_raft_log_entries.py
	python3 tests/test_env_inventory.py
	python3 tests/test_err_values.py
	python3 tests/test_gate101_scripts.py
	python3 tests/test_destructive_guards.py
	python3 tests/test_k436_sender_obs.py
	python3 tests/test_k378_rebuild_reply.py
	python3 tests/test_build_libfuse.py
	python3 tests/test_efs_build.py
	python3 scripts/gen_settings.py --check
	python3 scripts/check_k_register.py
	python3 scripts/check_include_boundary.py --selftest
	python3 scripts/meta-ls.py --selftest
	python3 tests/test_k_register.py
	python3 tests/faults/harness.py --self-test
	python3 tests/test_k136_digest_verdict.py
	python3 tests/test_k136_create_capture.py
	python3 tests/test_k161_retained_create_parent.py
	python3 tests/test_k583_held_follower_create.py
	python3 tests/test_k189_still_local.py
	python3 tests/test_k161_fault_hooks.py
	python3 tests/test_k164_rmdir_order.py
	python3 tests/test_k166_rename_dseq.py
	python3 tests/test_k136_own_group.py
	python3 tests/test_k136_parent_lifetime.py
	python3 tests/test_k136_create_stamp.py
	python3 tests/test_k136_digest_kinds.py
	python3 tests/test_k136_digest_live.py
	python3 tests/test_k136_stage_hint_fill.py
	python3 tests/test_k381_stage_hint_unhosted.py
	python3 tests/test_graph_community_labels.py
	python3 tests/test_leader_placement.py
	python3 tests/test_k475_silent.py
	python3 tests/csrc.py
	python3 tests/test_env_removed.py
	python3 tests/test_cli_surface.py
	python3 tests/test_cli_docs.py
	python3 tests/test_write_cost_profile.py
	python3 tests/test_resync_admission.py
	python3 tests/test_direct_io_required.py
	python3 tests/test_rdma_trace.py
	python3 tests/test_transport_select.py
	python3 tests/test_retired_root_markers.py
	python3 tests/faults/test_create_retry_fault.py
	python3 tests/faults/test_create_retry_integrated.py
	python3 tests/faults/test_append_cleanup_retry.py
	./tests/test_put_storage_fence
	./tests/test_put_seq_floor
	./tests/test_put_stream_sweep
	python3 tests/test_storage_fence_members.py
	python3 tests/test_pack_object_remote.py
	python3 tests/test_storage_fence_retry.py
	python3 tests/test_session_finish_retry.py
	python3 tests/test_session_revoke_parallel.py
	./tests/test_put_upload_server
	python3 tests/test_rebuild_local_authority.py
	python3 tests/test_recovery_seal_race.py
	python3 tests/test_recovery_stream_sweep.py
	python3 tests/test_k383_recovery_forward.py
	./tests/test_put_orphan_server
	./tests/test_data_commit
	./tests/test_data_commit_index
	./tests/test_k490_lost_copy
	./tests/test_k490_member_mark
	python3 tests/test_k490_rewrite_short.py
	python3 tests/test_k490_truncate_unread.py
	python3 tests/test_orcd_dd_profile.py
	python3 tests/test_orcd_ior_exit.py
	python3 tests/test_applied_interval.py
	python3 tests/test_cursor_checkpoint.py
	python3 tests/test_lookup_errno.py
	python3 tests/test_lookup_parent_authority.py
	python3 tests/test_lookup_parent_wire.py
	python3 tests/test_lookup_parent_boundary.py
	python3 tests/test_storage_capacity.py
	python3 tests/test_status_version.py
	python3 tests/test_status_capacity.py
	python3 tests/test_k383_status.py
	python3 tests/test_create_credentials.py
	python3 tests/test_permission_groups.py
	python3 tests/test_chown_permissions.py
	python3 tests/test_k450_capable.py
	python3 tests/test_readdir_collection.py
	python3 tests/test_readdir_source_cursor.py
	python3 tests/test_readdir_migration_race.py
	python3 tests/test_dir_migrate_visibility.py
	python3 tests/test_recovery_pin_owner.py
	python3 tests/test_dir_migrate_route.py
	python3 tests/test_access_permissions.py
	python3 tests/test_five_permissions.py
	python3 tests/test_write_privileges.py
	python3 tests/test_write_taken_back_exclusive.py
	python3 tests/test_permission_metadata_question.py
	python3 tests/test_k204_getattr_eio.py
	python3 tests/test_k236_one_request_proof.py
	python3 tests/test_k236_shared_call_table.py
	python3 tests/test_k204_lookup_eio.py
	python3 tests/test_k517_reply_errno.py
	python3 tests/test_k517_reply_range.py
	python3 tests/test_posix_identity.py
	python3 tests/test_posix_export_root_access.py
	python3 tests/test_posix_sparse_seek_boundary.py
	python3 tests/test_posix_low_cache_driver.py
	python3 tests/test_rename_flags.py
	python3 tests/test_k293_rename_cells.py
	python3 tests/test_attribute_authority_errno.py
	python3 tests/test_read_errno.py
	python3 tests/test_opendir_authority_errno.py
	python3 tests/test_xattr_names.py
	python3 tests/test_k478_errno.py
	python3 tests/test_soak_store_usage.py
	python3 tests/test_soak_work_paths.py
	python3 tests/test_soak_symlink_probe.py
	python3 tests/test_soak_fixture_archive.py
	python3 tests/test_soak_close_continuous.py
	python3 tests/test_soak_prepare_continuous.py
	python3 tests/test_soak_start_continuous.py
	python3 tests/test_soak_deep_phase.py
	python3 tests/test_soak_closure_gate.py
	python3 tests/test_soak_monitor_shutdown.py
	python3 tests/test_soak_continuous_coverage.py
	python3 tests/test_soak_diagnostic_lease.py
	python3 tests/test_soak_diagnostic_containment.py
	python3 tests/test_soak_deep_phase_only.py
	python3 tests/test_soak_lock_failure_attribution.py
	python3 tests/test_soak_names_phase_only.py
	python3 tests/test_soak_mtime_phase_only.py
	python3 tests/test_soak_listing_phase_only.py
	python3 tests/test_soak_roundtrip_phase_only.py
	python3 tests/test_soak_names_launch.py
	python3 tests/test_soak_put_attribution.py
	python3 tests/test_readdir_phase_observer.py
	python3 tests/test_concurrent_create_observer.py
	python3 tests/test_put_phase.py
	python3 tests/test_soak_snapshot_ring.py
	python3 tests/test_soak_service.py
	python3 tests/test_soak_retry_tracker.py
	python3 tests/test_soak_workload_accounting.py
	python3 tests/test_soak_lease_writer.py
	python3 tests/test_soak_write_diagnostics.py
	python3 tests/test_xattr_rpc_identity.py
	python3 tests/test_xattr_wire.py
	python3 tests/test_unlink_authority_errno.py
	python3 tests/test_fallocate_errno.py
	python3 tests/test_virtual_export_handles.py
	python3 tests/test_fuse_open_reply.py
	python3 tests/test_k131_open_gone.py
	python3 tests/test_k470_open_real.py
	python3 tests/test_k159_lookup_replaced.py
	python3 tests/test_k159_lease_intent_wait.py
	python3 tests/test_k159_lookup_pin.py
	python3 tests/test_k159_lookup_retry.py
	python3 tests/test_fuse_lease_retention.py
	python3 tests/test_k547_no_grant0_bytes.py
	python3 tests/test_k653_silent_image.py
	python3 tests/test_k663_raft_open_errors.py
	python3 tests/test_k21_retry_fairness.py
	python3 tests/test_inode_lock_stripes.py
	python3 tests/test_create_admission_wait.py
	python3 tests/test_lookup_replacement.py
	python3 tests/test_lookup_read_group.py
	python3 tests/test_readindex_operation.py
	python3 tests/test_readindex_completion.py
	python3 tests/test_readindex_publish.py
	python3 tests/test_host_view_spin.py
	python3 tests/test_readindex_pair.py
	python3 tests/test_readindex_tickets.py
	python3 tests/test_readindex_admission.py
	python3 tests/test_readindex_result.py
	python3 tests/test_readindex_coalescer.py
	python3 tests/test_read_waiters.py
	python3 tests/test_write_prof.py
	python3 tests/test_readindex_remote_pair.py
	python3 tests/test_read_retry_budget.py
	python3 tests/test_host_read_deadline.py
	python3 tests/test_peer_pool_deadline.py
	python3 tests/test_k420_pool_cooldown.py
	python3 tests/test_k457_eio_unit.py
	python3 tests/test_lookup_group_plan.py
	python3 tests/test_lookup_path_authority.py
	python3 tests/test_read_control_host.py
	python3 tests/test_queued_read_control.py
	python3 tests/test_raft_pending_reads.py
	python3 tests/test_prepare_cohort.py
	python3 tests/test_prepare_wait_progress.py
	python3 tests/test_k342_lane_batch.py
	python3 tests/test_revoke_redirect.py
	python3 tests/test_append_cohort.py
	python3 tests/test_append_images_one_shard.py
	python3 tests/test_cohort_oversize.py
	python3 tests/test_txn_coord_read_index.py
	python3 tests/test_not_running_answer.py
	python3 tests/test_not_running_reply.py
	python3 tests/test_remote_cmd_stopping_leader.py
	python3 tests/test_k589_stopped_forward.py
	python3 tests/test_k589_ticket_admit_eio.py
	python3 tests/test_k589_stop_cut_reply.py
	python3 tests/test_k664_reply_stamp.py
	python3 tests/test_k590_resend_unhosted.py
	python3 tests/test_dual_ladder_not_primary.py
	python3 tests/test_k497_report_unformed.py
	python3 tests/test_k497_second_copy.py
	python3 tests/test_hintless_ladders.py
	python3 tests/test_atomic_append_host.py
	python3 tests/test_host_cover_route.py
	python3 tests/test_k378_rebuild_return.py
	python3 tests/test_namespace_leader_route.py
	python3 tests/test_k149_rename_victim_order.py
	python3 tests/test_metadata_read_route.py
	python3 tests/test_namespace_admission_rounds.py
	python3 tests/test_mkdir_admission_apply.py
	python3 tests/test_session_combined_group.py
	python3 tests/test_namespace_authority.py
	python3 tests/test_w23_samples.py
	python3 tests/test_get_integrity.py
	python3 tests/test_query_rpc_routing.py
	python3 tests/test_mgmt_session_routing.py
	python3 tests/test_gc_status_expiry.py ./efs-mgmt
	python3 tests/test_mgmt_expiry_lookup.py
	python3 tests/test_expiry_cli.py ./efs-mgmt
	python3 tests/test_k163_stale_hint.py
	python3 tests/test_k168_hint_unit.py
	python3 tests/test_k168_hint_writers.py
	./tests/test_expiry
	python3 tests/test_session_admission.py
	python3 tests/test_close_effects.py
	python3 tests/test_session_cleanup_cli.py
	python3 tests/test_session_fence_finish.py
	python3 tests/test_publication_host.py
	python3 tests/test_txn_read_authority.py
	python3 tests/test_txn_read_reuse.py
	python3 tests/test_publication_rpc.py
	python3 tests/test_publication_session_rpc.py
	python3 tests/test_publication_session_reuse.py
	python3 tests/test_lease_edge_rpc.py
	python3 tests/test_lease_submission_proof.py
	python3 tests/test_lease_request.py
	python3 tests/test_lease_admission_lock.py
	python3 tests/test_identity_revocation.py
	python3 tests/test_put_ticket_rpc.py
	python3 tests/test_forward_once.py
	python3 tests/test_k33_setup.py
	python3 tests/test_own_run_lanes.py
	python3 tests/test_k05_mount_gate.py
	python3 tests/test_put_ticket_owner.py
	python3 tests/test_k408_ticket.py
	python3 tests/test_k171_ticket_wait.py
	python3 tests/test_k397_file_grant.py
	python3 tests/test_k587_create_attach.py
	python3 tests/test_put_ticket_compact.py
	python3 tests/test_stage3_tiny_ticket_rounds.py
	python3 tests/test_stage3_round_phases.py
	python3 tests/test_stage3_measurement.py
	python3 tests/test_p3j_private.py
	python3 tests/test_stage3_gh_capture.py
	python3 tests/test_stage3_h_correlation.py
	python3 tests/test_put_ticket_batch.py
	python3 tests/test_put_ticket_settle_apply.py
	python3 tests/test_put_drain.py
	python3 tests/test_k32_entry_count.py
	python3 tests/test_faults_env_ignored.py
	python3 tests/test_live_ticket_retry.py
	python3 tests/test_put_submission_proof.py
	python3 tests/test_ticket_status_pair.py
	python3 tests/test_ticket_operation_route.py
	python3 tests/test_report_append_join.py
	python3 tests/test_put_identity.py
	python3 tests/test_create_request.py
	python3 tests/test_retained_create_authority.py
	python3 tests/test_pending_create_cleanup.py
	python3 tests/test_k372_abandon_forward.py
	python3 tests/test_k372_abandon_map.py
	python3 tests/test_k372_abandon_receipt.py
	python3 tests/test_k372_client_abandon.py
	python3 tests/test_k372_create_wait_errno.py
	python3 tests/test_k372_owner_pick.py
	python3 tests/test_k372_session_end.py
	python3 tests/test_k372_silent_owner.py
	python3 tests/test_open_retry_fairness.py
	python3 tests/test_write_acceptance_gate.py
	python3 tests/test_write_gate_refusal.py
	python3 tests/test_mount_identity_rpc.py
	python3 tests/test_k466_release_log.py
	python3 tests/test_flock_description_release.py
	python3 tests/test_k226_record_lock_release.py
	python3 tests/test_readdir_permission_authority.py
	python3 tests/test_pending_create_command.py
	python3 tests/test_symlink_read_rpc.py
	python3 tests/test_lock_apply_verdict.py
	python3 tests/test_applied_cursor.py
	python3 tests/test_tiny_fragment_audit.py
	python3 tests/test_b_checks_driver.py
	python3 tests/test_d4_driver.py
	python3 tests/test_pub_unit_setup.py
	python3 tests/test_client_allocator.py
	python3 tests/test_client_large_alloc.py
	python3 tests/test_task_i_host_guard.py
	python3 tests/test_task_i_preserve.py
	python3 tests/test_sparse_metadata.py
	python3 tests/test_b_geometry_status.py
	python3 tests/test_task_i_alloc_probe.py
	python3 tests/test_mount_idle.py
	python3 tests/test_k42_fixture_cleanup.py
	python3 tests/test_read_recorded_nodes.py
	python3 tests/test_tmpdir_hygiene.py
	python3 tests/test_cgroup_store_inspection.py
	python3 tests/test_pressure_cohort.py
	python3 tests/test_alloc_value_guard.py
	python3 tests/test_commands_load_payloads.py
	python3 tests/test_direct_read_fork_oracle.py
	python3 tests/test_gate_rounds_cancel.py
	python3 tests/test_nuc_block_analysis.py
	python3 tests/test_nuc_controller_timeout.py
	python3 tests/test_orcd_ready.py
	python3 tests/test_pressure_admission.py
	python3 tests/test_pressure_background.py
	python3 tests/test_pressure_contention.py
	python3 tests/test_pressure_wait_budget.py
	python3 tests/test_k396_wait_clock.py
	python3 tests/test_k396_flush_room.py
	python3 tests/test_pressure_notifications.py
	python3 tests/test_k171_buffer_admission.py
	python3 tests/test_pressure_signals.py
	python3 tests/test_k170_drain_scratch.py
	python3 tests/test_k170_replay_refusal.py
	python3 tests/test_k170_open_flush.py
	python3 tests/test_pressure_index.py
	python3 tests/test_k570_pressure.py
	python3 tests/test_query_node_warmup.py
	python3 tests/test_runtime_exe_identity.py
	python3 tests/test_fuse_workers.py
	python3 tests/test_fuse_worker_options.py
	python3 tests/test_cluster_stop.py
	python3 tests/test_rdma_memcheck.py
	python3 tests/test_live_fixture_names.py
	python3 tests/test_k530_driver_options.py
	python3 tests/test_qualify_driver.py
	python3 tests/test_candidate_run.py
	python3 tests/test_soak_transport.py
	python3 tests/test_qualify_standalone.py
	python3 tests/test_qualify_rdma_live.py
	python3 tests/test_refit_test_budgets.py
	python3 tests/test_test_compare.py
	python3 tests/test_d39_shard_coverage.py
	python3 tests/test_gc_start_readiness.py
	python3 tests/test_gc_preferred_placement.py
	python3 tests/test_k121_log_counts.py
	python3 tests/test_k33_log_generations.py
	python3 tests/test_k33_janitor.py
	python3 tests/test_fault_gate_list.py
	python3 tests/test_run_fault_gate.py
	python3 tests/test_soak_driver.py
	python3 tests/test_memory_rule.py
	python3 tests/test_d39_parallel.py
	$(MAKE) test-fence-read
	$(MAKE) test-fence-view
	$(MAKE) test-wb-recovery
	$(MAKE) test-wb-runtime
	$(MAKE) test-stop-control
	$(MAKE) test-lookup-walk
	$(MAKE) test-fold-observation
	$(MAKE) test-create-errors
	$(MAKE) test-report-pressure
	./tests/test_reply_buffers
	./tests/test_reply_buffers key-failure
	./tests/test_bufpool
	./tests/test_buf_memory_limit
	python3 tests/test_read_admission.py
	python3 tests/test_rdcache_steal.py
	python3 tests/test_read_failure_admission.py
	python3 tests/test_read_refs_window.py
	python3 tests/test_put_window_chunk.py
	python3 tests/test_k185_read.py
	python3 tests/test_k401_prefetch.py
	python3 tests/test_k668_view_kept.py
	python3 tests/test_k668_read_recall.py
	python3 tests/test_k675_poll.py
	python3 tests/test_k401_stale_image.py
	python3 tests/test_query_capacity_mount.py
	python3 tests/test_rollup_allocation_failure.py
	python3 tests/test_rollup_budget.py
	python3 tests/test_recorder_stop.py
	python3 tests/test_recorder_start.py
	python3 tests/test_address_parser.py
	python3 tests/test_lane_bootstrap_export.py
	./tests/test_wire
	./tests/test_tcp_counts
	./tests/test_tcp_recv_timeout
	./tests/test_declaration_gate
	./tests/test_k398_late_join
	python3 tests/test_declaration_gate_handler.py
	python3 tests/test_rdma_fork_poller.py
	python3 tests/k483_exit.py
	python3 tests/test_k484_session_retry.py
	python3 tests/test_k408_evict.py
	python3 tests/test_kv_kind_unique.py
	python3 tests/test_live_protocol_version.py
	python3 tests/test_live_ticketed_put.py
	./tests/test_data
	./tests/test_kv
	python3 tests/test_kv_mem_batch_work.py
	./tests/test_rdma_xprt
	./tests/test_rdma_segmented normal
	./tests/test_rdma_segmented chain
	./tests/test_rdma_segmented interrupt
	./tests/test_rdma_segmented tcp-violation
	./tests/test_rdma_segmented deadline
	./tests/test_rdma_segmented burst
	./tests/test_rdma_segmented burst-asym
	./tests/test_rdma_segmented return-pair
	./tests/test_rdma_segmented return-four
	./tests/test_rdma_segmented churn
	python3 tests/test_host_outbox.py
	python3 tests/test_k367_beat.py
	python3 tests/test_k367_retract.py
	python3 tests/test_k545_reads_refused.py
	python3 tests/test_k545_halted_member.py
	python3 tests/test_k545_attach_fail_reader.py
	python3 tests/test_k545_image_refused.py
	python3 tests/test_k546_undecided_waits.py
	python3 tests/test_k395_member_types.py
	python3 tests/test_k546_walk_cut.py
	python3 tests/test_k546_hidden_row.py
	python3 tests/test_k546_hidden_store.py
	python3 tests/test_k546_row_serve.py
	python3 tests/test_k546_resolve_between.py
	python3 tests/test_k546_segment_absent.py
	python3 tests/test_raft_read_probe.py
	python3 tests/test_raft_read_admission.py
	python3 tests/test_kv_leader_pressure.py
	python3 tests/test_posix_timeout_zombie.py
	python3 tests/test_host_pending_entries.py
	python3 tests/test_raft_slow_sync.py
	python3 tests/test_host_inbox.py
	python3 tests/test_k121_recapture.py
	python3 tests/test_k165_rename_stale_pause.py
	python3 tests/test_k165_pin_source.py
	python3 tests/test_k165_drop_faults.py
	python3 tests/test_txn_prepare_batch.py
	python3 tests/test_txn_prepare_batch_rename.py
	python3 tests/test_txn_prepare_batch_link.py
	python3 tests/test_txn_prepare_batch_create.py
	python3 tests/test_k167_victim_lease_recheck.py
	python3 tests/test_k167_truncate_estale.py
	python3 tests/test_k167_setattr_estale.py
	python3 tests/k467_setattr.py
	python3 tests/test_k510_setattr_resend.py
	python3 tests/test_k510_truncate_attr.py
	python3 tests/test_k121_late_truncate.py --judge-selftest
	python3 tests/test_k134_mtime_rerun.py
	python3 tests/test_k165_report_wait.py
	python3 tests/test_host_batch_handoff.py
	python3 tests/test_k341_read_round_start.py
	python3 tests/test_k232_leader_hold.py
	python3 tests/test_receive_persist.py
	python3 tests/test_raft_sync_rotation.py
	python3 tests/test_host_checkpoint.py
	python3 tests/test_checkpoint_worker.py
	python3 tests/test_kv_prefix_worker.py
	python3 tests/test_host_retire.py
	python3 tests/test_recv_overlap.py
	python3 tests/test_store_mkdir.py
	python3 tests/test_kv_mtab_batch.py
	python3 tests/test_kv_lookup_miss.py
	python3 tests/test_kv_l1_ranges.py
	python3 tests/test_split_decisions.py
	python3 tests/test_kv_key_prefix.py
	./tests/faults/test_kv_compact_crash
	./tests/test_query_policy
	./tests/test_query_catalog
	./tests/test_query_disk
	./tests/test_query_refresh
	./tests/test_name_index
	./tests/test_bench_latency
	./tests/test_store_overwrite
	./tests/test_directory_sync_group
	python3 tests/test_meta_flush_batch.py && python3 tests/test_kv_flush_finish.py
	python3 tests/test_kv_flush_thread.py
	python3 tests/test_kv_compact_no_wait.py
	./tests/test_put_ticket
	./tests/test_k122_late_report
	./tests/test_put_orphan
	./tests/test_store_gc
	./tests/test_store_gc unlimited
	./tests/test_k355_delete_root
	./tests/test_k505_read_root
	./tests/test_k391_restart_upload
	./tests/test_k592_fragment_longer
	./tests/test_k677_fragment_read_error
	./tests/test_k340_first_write
	./tests/test_k393_why
	./tests/test_k462_drive_spread
	./tests/test_k393_clock_writer
	./tests/test_k393_clock_peer
	./tests/test_iostats_snapshot
	python3 tests/test_metrics.py
	python3 tests/test_k408_metrics.py
	python3 tests/test_metrics_e2e_report.py
	./tests/test_writer_routing
	./tests/test_kv_snapshot_tail
	./tests/test_kv_seg_index
	./tests/test_kv_seg_bloom
	./tests/test_kv_block_hash
	python3 tests/test_raft_replay_reads.py
	python3 tests/test_raft_append_offsets.py
	python3 tests/test_k584_raft_replay_durable.py
	./tests/test_mtime_barrier
	./tests/test_session_owned_capture
	./tests/test_session_fence_guard
	python3 scripts/reviews/k05_mtime_fence_capture.py
	./tests/test_publication_session
	./tests/test_publication_ack
	./tests/test_pub_stage
	./tests/test_k208_old_epoch_set
	python3 tests/test_k335_decided_lock.py
	./tests/test_k211_pin_claim
	./tests/test_publication_recovery
	./tests/test_meta_apply test_k114_truncate_identity
	./tests/test_meta_apply test_k122_stamp_survives
	./tests/test_meta_apply test_k121_truncate_precond test_k121_session_at_apply test_k121_guard test_k121_window_open test_k121_unlink_guard
	./tests/test_txn test_decision_item
	./tests/test_append_transaction k114
	./tests/test_append_receipt
	./tests/test_append_cleanup
	./tests/test_append_interleave
	python3 tests/test_append_prepare_batch.py
	python3 tests/test_mtime_prepare_batch.py
	python3 tests/test_meta_cmd_namespace.py
	python3 tests/test_submit_unknown_tag.py
	python3 tests/test_append_catchup_host.py
	python3 tests/test_k196_txid_unique.py
	python3 tests/test_k148_peer_silent.py
	python3 tests/test_fin_abort_handoff.py
	python3 tests/test_append_single_host.py
	./tests/test_retained_namespace_audit
	./tests/test_lane_bootstrap_recovery
	./tests/test_raft
	EFS_TEST_EARLY_READ_ACK=1 ./tests/test_raft
	./tests/test_follower_bound
	./tests/faults/test_reduce_scan_unlocked
	./tests/test_sim
	./tests/test_txn
	./tests/test_txn_resolve_faults
	python3 tests/test_txn_decision_sweep.py
	python3 tests/test_txn_recovery_priority.py
	python3 tests/test_txn_recover_thread.py
	python3 tests/test_remote_cmd_halted_peer.py
	python3 tests/test_client_leader_forget.py
	python3 tests/test_k395_client_dual_reds.py
	python3 tests/test_k395_client_shard_reds.py
	python3 tests/test_txn_apply_exact.py
	./tests/test_shared_primitives
	python3 tests/test_txn_apply_retry.py
	python3 tests/test_txn_batch_apply.py
	python3 tests/test_txn_batch_mixed.py
	python3 tests/test_publication_persistence.py
	python3 tests/test_follower_read_redirect.py
	python3 tests/test_query_snapshot_failover.py
	python3 tests/test_query_page_sessions.py
	python3 tests/test_query_root_refusals.py
	python3 tests/test_query_capture_retry.py
	python3 tests/test_query_page_barriers.py
	python3 tests/test_query_stats_snapshot.py
	python3 tests/test_query_retained_orphan.py
	python3 tests/test_query_callback_affinity.py
	python3 tests/test_feature_poll_deadline.py
	python3 tests/test_feature_discovery_status.py
	python3 tests/test_close_inspector_scope.py
	python3 tests/test_close_retire_fastpath.py
	python3 tests/test_orphan_discovery_slices.py
	python3 tests/test_close_retire_batch.py
	python3 tests/test_store_tls.py
	python3 tests/test_report_session_admission.py
	python3 tests/test_report_owner_prepare.py
	python3 tests/test_namespace_owner_once.py
	python3 tests/test_gc_backlog_idle.py
	python3 tests/test_put_orphan_spin.py
	python3 tests/test_put_orphan_proof.py
	python3 tests/test_gc_fragment_backlog.py
	python3 tests/test_gc_inode_fanout.py
	python3 tests/test_gc_reap_shutdown.py
	python3 tests/test_reap_fairness.py
	python3 tests/test_trunc_gc_fairness.py
	python3 tests/test_k_trunc_pick.py
	python3 tests/test_k379_trunc_unhosted.py
	python3 tests/test_statfs_refresh_order.py
	python3 tests/test_tiny_overload_oracle.py
	python3 tests/test_session_register_verdict.py
	python3 tests/test_namespace_session_apply.py
	python3 tests/test_k138_replay.py
	python3 tests/test_gc_session_admission.py
	python3 tests/test_partition_fence_verdict.py
	python3 tests/test_mkdir_committed_reply.py
	python3 tests/test_namespace_receipt_pending.py
	python3 tests/test_k210_receipt_after_name_check.py
	python3 tests/test_k652_parent_gone_resend.py
	python3 tests/test_mkdir_parent_gone.py
	python3 tests/test_query_loaded_oracle.py
	python3 tests/test_valgrind_verdict.py
	python3 tests/test_txn_parts_bounds.py
	python3 tests/test_txn_stack_frames.py
	python3 tests/test_prepare_bounds.py
	python3 tests/test_raft_tail.py
	python3 tests/test_query_policy_forward.py
	python3 tests/test_command_policy_mount.py
	python3 tests/test_query_rpc_retry.py
	python3 tests/test_query_target_route.py
	python3 tests/test_posix_query_budget.py
	python3 tests/test_namespace_bounds.py
	python3 tests/test_k126_rename_split_absent.py
	python3 tests/test_namespace_fixture.py
	python3 tests/test_namespace_envelope_fixture.py
	python3 tests/test_deepsteps_transparent.py
	python3 tests/test_query_work_trace.py
	python3 tests/test_gc_fixture_drain.py
	python3 tests/test_gc_files_vanish.py
	python3 tests/test_rename_budget.py
	python3 tests/test_k206_namespace_size.py
	python3 tests/test_k224_table_race.py
	./tests/test_namespace_session
	./tests/test_k005_unregistered_units
	./tests/test_session
	./tests/test_erasure
	./tests/test_frag_record
	./tests/test_fragment_layout
	./tests/test_sum_sizes
	./tests/test_small_segment
	./tests/test_packed_segment
	./tests/test_pack_ledger
	./tests/test_pack_ledger_recovery
	./tests/test_pack_switch
	./tests/test_pack_candidate_alive
	./tests/test_packed_reader
	./tests/test_segment_reply
	./tests/test_child_vec_index
	./tests/test_crc32
	./tests/test_kv_seg_stdio
	./tests/test_kv_snap_import
	./tests/test_snap_import_host
	./tests/test_k591_rec_mark_order
	./tests/test_snap_import_pump
	./tests/test_k664_import_stamp
	./tests/test_snap_cut_unsynced
	./tests/test_snap_offered_unsynced
	./tests/test_kv_compact_manifest_view
	./tests/test_kv_manifest_order
	./tests/test_kv_manifest_open
	./tests/test_kv_seg_open_errno
	./tests/test_k580_flush_error sweep
	./tests/test_k580_flush_error drain
	./tests/test_k580_flush_error merge
	./tests/test_k580_flush_error nothread
	./tests/test_k580_flush_error listalloc
	./tests/test_k580_flush_error nomemread
	./tests/test_k503_export_memory
	./tests/test_k503_merge
	./tests/test_k507_damaged_apply
	./tests/test_wal_failed_halt
	./tests/test_wal_failed_three
	./tests/test_kv_fold_reopen
	./tests/test_pack_validate_once
	./tests/test_kv_reader_gate
	./tests/test_placement
	./tests/test_b_geometry
	./tests/test_membership
	./tests/test_d173_identity
	./tests/test_d173_wire
	./tests/test_compact_inode
	./tests/test_d173_data_gate
	./tests/test_d173_delegation
	python3 tests/test_d173_lifecycle.py
	python3 tests/test_d173_refusal_table.py
	python3 tests/test_d173_full_member_only.py
	./tests/test_d173_discovery_mode
	./tests/test_d173_tool_refusal
	./tests/test_d173_hello
	./tests/test_member_view
	./tests/test_lock
	./tests/test_stage_evict
	./tests/test_wb_interface
	./tests/test_open_interface
	./tests/test_find_res_interface
	./tests/test_find_res_interface close_is_not_refused_at_fetch_limit
	./tests/test_put_window_interface
	./tests/test_group_view
	./tests/test_append_queue
	./tests/test_read_proof
	python3 scripts/check_group_view_privacy.py
	python3 scripts/check_group_view_privacy.py --self-test
	python3 tests/test_tests_for.py
	python3 tests/test_k018_trunc_sweep_busy.py
	python3 tests/test_k015_append_verdict.py
	python3 tests/test_k386_writer_verdict.py
	python3 tests/test_k213_whole.py
	python3 tests/test_seven_clients.py
	python3 tests/test_k392_verdict.py
	python3 tests/test_k393_pool_submission.py
	python3 tests/test_k395_sixcut_evidence.py
	./tests/test_hardlink_alias
	./tests/test_k637_unlink_rollup totals
	./tests/test_verification_matrix
	./tests/test_conn_fd

# Rebuild when public headers change (struct layouts in metadata.h, etc.).
# .build_id.stamp changes content (and mtime) only when the git id changes,
# so every object picks up a moved HEAD or dirty-flag flip — a stale object
# keeping the old -DEFS_BUILD_ID splits the cluster at the HELLO gate.
# It is updated while this Makefile is parsed, not by a FORCE recipe: make
# counts a FORCE target as remade under `make -n` and in every recursive
# make, so all objects looked out of date and scripts/make_test_summary.sh
# re-ran ~500 compiles serially from `make -n test`.
_build_id_stamp := $(shell echo '$(EFS_GIT_ID)' | cmp -s - .build_id.stamp 2>/dev/null || echo '$(EFS_GIT_ID)' > .build_id.stamp)

$(COMMON_OBJS) $(SERVER_OBJS) $(CLIENT_OBJS) $(BENCH_CLIENT_OBJ) $(BENCH_STORE_OBJS) $(MGMT_OBJ) $(TEST_SRCS:.c=.o): \
	$(wildcard include/efs/*.h) .build_id.stamp

src/wire/wire.o: include/efs/raft.h

$(LIB): $(COMMON_OBJS)
	ar rcs $@ $^

# Shared metadata code is linkable without building client or FUSE objects.
META_LIB = libefs-meta.a
META_MEMBER_OBJS = src/server/server_health.o src/server/meta_rejoin.o src/server/meta_nodes.o src/server/cluster_nodes.o
META_CORE_OBJS = $(filter-out src/client/%,$(COMMON_OBJS))
$(META_LIB): $(META_MEMBER_OBJS) $(META_CORE_OBJS)
	$(AR) rcs $@ $^

FULL_SERVER_OBJS = $(filter-out $(META_MEMBER_OBJS),$(SERVER_OBJS))
efsd: $(FULL_SERVER_OBJS) $(META_LIB) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(FULL_SERVER_OBJS) $(META_LIB) $(LIB) $(LDFLAGS)

# D173 metadata-only daemon. No target in the normal build depends on this.
META_EXCLUDED = src/server/store.o \
                src/server/store_nvme.o \
                src/server/put_fence.o \
                src/server/put_upload.o \
                src/server/put_orphan.o \
                src/server/packer.o \
                src/server/reclaim.o \
                src/server/segment_store.o \
                src/server/segment_rebuild.o \
                src/server/recovery.o \
                src/server/writer.o
META_SERVER_OBJS = $(filter-out $(META_EXCLUDED) $(META_MEMBER_OBJS),$(SERVER_OBJS)) src/server/storage_none.o
efsd-meta: $(META_SERVER_OBJS) $(META_LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(META_SERVER_OBJS) $(META_LIB) $(LDFLAGS)

efs-fuse: $(CLIENT_OBJS) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -o $@ $(CLIENT_OBJS) $(LIB) $(LDFLAGS) $(FUSE_LIBS)

# make libfuse [LIBFUSE_VERSION=3.X.Y] [LIBFUSE_PREFIX=dir] [LIBFUSE_FORCE=1]
#   [LIBFUSE_TARBALL=fuse-3.X.Y.tar.gz]: the engine of scripts/deploy-libfuse.sh, the version in
#   scripts/deps/libfuse.version by default. By itself it builds into deps/libfuse, only when asked.
.PHONY: libfuse
libfuse:
	LIBFUSE_VERSION='$(LIBFUSE_VERSION)' LIBFUSE_PREFIX='$(LIBFUSE_PREFIX)' LIBFUSE_FORCE='$(LIBFUSE_FORCE)' \
	  LIBFUSE_TARBALL='$(LIBFUSE_TARBALL)' bash scripts/deps/build_libfuse.sh

efs-bench: $(BENCH_CLIENT_OBJ) $(BENCH_STORE_OBJS) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -Wl,--gc-sections -o $@ $(BENCH_CLIENT_OBJ) $(BENCH_STORE_OBJS) $(LIB) $(LDFLAGS)

# Metadata KV store bench (src/bench/README.md); not part of `all`.
KV_BENCH_SRC = src/bench/efs_kv_bench.c src/bench/kv_model.c src/bench/kv_bulk.c src/bench/kv_ops.c
# --wrap: --model efsd counts the time the store's locks are waited on.
# D253: count and checksum the replicated rows of a stopped metadata store, writing nothing; not part of `all`.
efs-meta-inspect: src/bench/meta_inspect.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

efs-kv-bench: $(KV_BENCH_SRC) src/bench/kv_scale.h src/bench/kv_model.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/meta/meta_apply -Wl,--wrap=pthread_mutex_lock,--wrap=pthread_rwlock_rdlock,--wrap=pthread_rwlock_wrlock -o $@ $(KV_BENCH_SRC) $(LIB) $(LDFLAGS) -lm

$(CLIENT_OBJS): CFLAGS += $(FUSE_CFLAGS)
# A new private libfuse (make libfuse) recompiles and relinks the client.
$(CLIENT_OBJS) efs-fuse: $(wildcard $(EFS_FUSE_PREFIX)/lib/pkgconfig/fuse3.pc)

# The prefix a build uses (scripts/make_test_summary.sh asks).
.PHONY: fuse-prefix
fuse-prefix:
	@echo $(EFS_FUSE_PREFIX)

efs-mgmt: $(MGMT_OBJ) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(MGMT_OBJ) $(LIB) $(LDFLAGS)

# These exercise production ownership/budget helpers with allocator/RDMA stubs.
tests/test_reply_buffers: tests/test_reply_buffers.c src/client/reply_buffers.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< -lpthread

tests/test_bufpool: tests/test_bufpool.c src/common/common.c src/common/settings.c src/client/bufpool.c src/client/buf_memory_limit.h src/client/writer_state.c include/efs/writer_state.h include/efs/writer_ranges.h src/client/client_internal.h src/client/progress.c src/client/progress.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/client/progress.c src/common/common.c src/common/settings.c src/common/version.c -lpthread

tests/test_buf_memory_limit: tests/test_buf_memory_limit.c src/client/buf_memory_limit.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $<

tests/test_bufpool_cgroup: tests/test_bufpool_cgroup.c src/client/bufpool.c src/client/buf_memory_limit.h src/client/progress.c src/client/progress.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/client/progress.c src/common/common.c src/common/settings.c src/common/version.c -lpthread

test-client-memory: tests/test_reply_buffers tests/test_bufpool tests/test_buf_memory_limit
	python3 tests/test_fuse_workers.py
	python3 tests/test_fuse_worker_options.py
	python3 tests/test_fuse_open_reply.py
	python3 tests/test_fuse_lease_retention.py
	python3 tests/test_k21_retry_fairness.py
	python3 tests/test_inode_lock_stripes.py
	python3 tests/test_create_admission_wait.py
	./tests/test_reply_buffers
	./tests/test_reply_buffers key-failure
	./tests/test_bufpool
	./tests/test_buf_memory_limit
	python3 tests/test_read_admission.py
	python3 tests/test_read_failure_admission.py
	python3 tests/test_read_refs_window.py
	python3 tests/test_k185_read.py
	python3 tests/test_k401_prefetch.py
	python3 tests/test_k668_view_kept.py
	python3 tests/test_k668_read_recall.py
	python3 tests/test_k675_poll.py
	python3 tests/test_k401_stale_image.py
	python3 tests/test_client_memory.py
	python3 tests/test_client_allocator.py
	python3 tests/test_rollup_allocation_failure.py
	python3 tests/test_rollup_budget.py
	python3 tests/test_recorder_stop.py
	python3 tests/test_recorder_start.py
	python3 tests/test_address_parser.py
	python3 tests/test_lane_bootstrap_export.py

$(filter src/client/%.o,$(COMMON_OBJS)) $(CLIENT_OBJS) $(BENCH_CLIENT_OBJ): src/client/client_internal.h include/efs/wb_recovery.h src/client/progress.h
src/client/write.o src/client/read.o src/client/put_window.o: src/client/put_window.h
src/client/progress.o src/client/write.o src/client/efs_fuse/writeback.o: src/client/progress.h
src/client/rw_span.o src/client/efs_fuse/write.o src/client/efs_fuse/open.o: src/client/rw_span.h src/client/progress.h
$(CLIENT_OBJS): $(wildcard src/client/efs_fuse/*.h) src/client/reply_buffers.h src/client/stop_control.h
$(META_APPLY_SRCS:.c=.o): $(wildcard src/meta/meta_apply/*.h)
src/raft/raft_disk.o src/raft/raft_log.o: src/raft/raft_disk_internal.h

tests/test_store_durability: tests/test_store_durability.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/bench/writer.o $(LIB) $(LDFLAGS)

tests/test_verification_matrix: tests/test_verification_matrix.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/bench/writer.o $(LIB) $(LDFLAGS)

# K598: the handler's RDMA dispatch lines, as they are, for test_store_overwrite's copy count.
tests/k598_dispatch.inc: src/server/handler.c
	sed -n '/^ *type = frame\[4\];/,/^ *rdma_frame = 1;/p' $< > $@

tests/test_store_overwrite: tests/test_store_overwrite.c tests/k598_dispatch.inc src/common/rdma_message.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -U_FORTIFY_SOURCE -Dmemcpy=k598_memcpy -Dmemmove=k598_memmove -c -o $@_rmsg.o src/common/rdma_message.c
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< $@_rmsg.o src/bench/writer.o src/bench/storage_roots.o $(LIB) $(LDFLAGS)

tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_k355_delete_root: tests/test_k355_delete_root.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_k505_read_root: tests/test_k505_read_root.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_k592_fragment_longer: tests/test_k592_fragment_longer.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_k677_fragment_read_error: tests/test_k677_fragment_read_error.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_reclaim: tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/bench/writer.o src/bench/storage_roots.o $(LIB) $(LDFLAGS)

tests/test_ba_delete_accounting: tests/test_ba_delete_accounting.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/bench/writer.o $(LIB) $(LDFLAGS)

tests/test_ba_upload_retire: tests/test_ba_upload_retire.c tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/store_nvme.c src/server/put_upload.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_k462_drive_spread: tests/test_k462_drive_spread.c src/server/server_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/server -o $@ $<

tests/test_k393_why: tests/test_k393_why.c src/client/degraded_reason.c src/client/degraded_reason.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $<

tests/test_iostats_snapshot: tests/test_iostats_snapshot.c src/server/iostats.c src/server/server_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/server/iostats.c -lpthread

tests/test_k393_clock_writer: tests/test_k393_clock_writer.c src/server/writer.c src/server/server_internal.h src/common/metrics.c
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/common/metrics.c -lpthread

tests/test_k393_clock_peer: tests/test_k393_clock_peer.c src/server/peer_pool.c src/server/server_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/server -o $@ $< -lpthread

tests/test_writer_routing: tests/test_writer_routing.c src/server/writer.c src/server/server_internal.h src/common/metrics.c
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/common/metrics.c -lpthread

tests: $(TEST_BINS)

# Task DM: the real write-back pool through writeback.h; the test defines the
# PUT path and the helpers writeback.c takes from other files, so no $(LIB).
# --wrap=pthread_create lets it fail one worker start (Task DT).
tests/test_wb_interface: tests/test_wb_interface.c src/client/efs_fuse/writeback.c src/client/progress.c src/client/progress.h $(wildcard src/client/efs_fuse/*.h) src/client/client_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client -o $@ $< src/client/efs_fuse/writeback.c src/client/progress.c -Wl,--wrap=pthread_create $(LDFLAGS)

# Task EB: the real open-reference table through open.h; the test defines the
# lease edge RPCs and the helpers open.c takes from other files, so no $(LIB).
tests/test_open_interface: tests/test_open_interface.c src/client/efs_fuse/open.c $(wildcard src/client/efs_fuse/*.h) src/client/client_internal.h src/client/progress.c src/client/progress.h
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client -o $@ $< src/client/efs_fuse/open.c src/client/progress.c $(LDFLAGS)

# Task EC: the real .find result cache through find_res.h; the test defines
# the query RPC, the caller context and the virtual-inode helpers, so no $(LIB).
tests/test_find_res_interface: tests/test_find_res_interface.c src/client/efs_fuse/find_res.c $(wildcard src/client/efs_fuse/*.h) src/client/client_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client -o $@ $< src/client/efs_fuse/find_res.c $(LDFLAGS)

# Task U1: the real PUT window through put_window.h; the test defines the two
# symbols the module takes from elsewhere (RPC deadline, pressure notify), so no $(LIB).
tests/test_k176_full_verdict: tests/test_k176_full_verdict.c src/client/put_full.h include/efs/protocol.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/client -o $@ $<

tests/test_put_window_interface: tests/test_put_window_interface.c src/client/put_window.c src/client/put_window.h src/client/client_internal.h src/client/progress.c src/client/progress.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/client -o $@ $< src/client/put_window.c src/client/progress.c $(LDFLAGS)

# K142: the ordered append wait, pure data structure with a parameter clock.
tests/test_append_queue: tests/test_append_queue.c src/server/append_queue.c src/server/append_queue.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/server -o $@ $< src/server/append_queue.c $(LDFLAGS)

# Task V3: the real group view through group_view.h; the test defines the Raft core getters
# it takes, so no $(LIB).
tests/test_group_view: tests/test_group_view.c src/server/group_view.c src/server/group_view.h src/server/group_view_impl.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/server -o $@ $< src/server/group_view.c $(LDFLAGS)

# Task V4: the real read-proof owner and group view through read_proof.h; the test defines the Raft core
# getters, the six host functions and three library calls it takes, so no $(LIB).
tests/test_read_proof: tests/test_read_proof.c tests/read_proof_wait_probe.h tests/k408_fake_clock.h include/efs/condclock.h src/server/read_proof.c src/server/read_proof.h src/server/read_proof_impl.h src/server/read_proof_host.h src/server/read_index_pair_remote.h src/server/group_view.c src/server/group_view.h src/server/group_view_impl.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/server -include tests/read_proof_wait_probe.h -o $@ $< src/server/read_proof.c src/server/group_view.c $(LDFLAGS)

tests/live/k201_committed_read: tests/live/k201_committed_read.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

# K88 Task DK: the slot-less library writer on real daemons (test_k88_chunk_hints_live.py).
tests/test_k88_chunk_hints: tests/test_k88_chunk_hints.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/client -o $@ $< $(LIB) $(LDFLAGS)

tests/test_telemetry: tests/test_telemetry.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_d173_identity: tests/test_d173_identity.c src/server/member_store.c src/server/member_store.h $(META_LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/server/member_store.c $(META_LIB) $(LDFLAGS)

tests/test_compact_inode: tests/test_compact_inode.c include/efs/compact_inode.h include/efs/protocol.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LDFLAGS)

tests/test_d173_wire tests/test_d173_delegation: %: %.c src/server/metadata_only.h $(META_LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(META_LIB) $(LDFLAGS)

tests/test_d173_hello: tests/test_d173_hello.c include/efs/protocol.h include/efs/common.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LDFLAGS)

tests/test_d173_tool_refusal: tests/test_d173_tool_refusal.c include/efs/protocol.h include/efs/common.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LDFLAGS)

tests/test_d173_discovery_mode: tests/test_d173_discovery_mode.c include/efs/protocol.h include/efs/common.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LDFLAGS)

tests/test_d173_data_gate: tests/test_d173_data_gate.c include/efs/protocol.h include/efs/common.h src/server/metadata_only.h include/efs/txn.h include/efs/meta_cmd.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LDFLAGS)

tests/test_membership: tests/test_membership.c src/server/member_store.c src/server/member_store.h src/server/discovery.c src/server/discovery.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_membership.c src/server/member_store.c src/server/discovery.c $(LIB) $(LDFLAGS)

src/sim/sim.o: src/sim/sim.c src/sim/sim_internal.h include/efs/sim.h include/efs/store.h include/efs/kv.h include/efs/meta_apply.h include/efs/transport.h include/efs/opid.h include/efs/raft.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_raft.o: src/sim/sim_raft.c src/sim/sim_internal.h include/efs/sim.h include/efs/raft.h include/efs/meta_apply.h include/efs/opid.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_ctrl.o: src/sim/sim_ctrl.c src/sim/sim_internal.h include/efs/sim.h include/efs/raft.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_txn.o: src/sim/sim_txn.c src/sim/sim_internal.h include/efs/sim.h include/efs/txn.h include/efs/kv_key.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_sess.o: src/sim/sim_sess.c src/sim/sim_internal.h include/efs/sim.h include/efs/session.h include/efs/kv_key.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_dir.o: src/sim/sim_dir.c src/sim/sim_internal.h include/efs/sim.h include/efs/dir_layout.h include/efs/kv_key.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_lock.o: src/sim/sim_lock.c src/sim/sim_internal.h include/efs/sim.h include/efs/lock.h include/efs/kv_key.h include/efs/meta_cmd.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_disk.o: src/sim/sim_disk.c src/sim/sim_internal.h include/efs/sim.h include/efs/kv.h include/efs/kv_lsm.h include/efs/raft_disk.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

src/sim/sim_ns.o: src/sim/sim_ns.c src/sim/sim_internal.h include/efs/sim.h include/efs/txn.h include/efs/kv_key.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/sim -c -o $@ $<

tests/test_sim: tests/test_sim.c src/sim/sim.o src/sim/sim_raft.o src/sim/sim_ctrl.o src/sim/sim_txn.o src/sim/sim_ns.o src/sim/sim_sess.o src/sim/sim_dir.o src/sim/sim_lock.o src/sim/sim_disk.o tests/faults/meta/dir_layout.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ tests/test_sim.c src/sim/sim.o src/sim/sim_raft.o src/sim/sim_ctrl.o src/sim/sim_txn.o src/sim/sim_ns.o src/sim/sim_sess.o src/sim/sim_dir.o src/sim/sim_lock.o src/sim/sim_disk.o tests/faults/meta/dir_layout.o $(LIB) $(LDFLAGS)

# Not part of `make test`: the suite exits 2 without real integration, and
# that must not be turned into a green unit run.
tests/faults/fault_sim: tests/faults/fault_sim.c src/sim/sim.o src/sim/sim_raft.o src/sim/sim_ctrl.o src/sim/sim_txn.o src/sim/sim_ns.o src/sim/sim_sess.o src/sim/sim_dir.o src/sim/sim_lock.o src/sim/sim_disk.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ tests/faults/fault_sim.c src/sim/sim.o src/sim/sim_raft.o src/sim/sim_ctrl.o src/sim/sim_txn.o src/sim/sim_ns.o src/sim/sim_sess.o src/sim/sim_dir.o src/sim/sim_lock.o src/sim/sim_disk.o $(LIB) $(LDFLAGS)

%: %.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

src/client/inode_rpc.o: src/client/metadata_read_route.h
src/client/inode_rpc.o src/client/efs_fuse/append.o: include/efs/busy_pace.h

tests/measure/metadata_route_smoke: tests/measure/metadata_route_smoke.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/measure/getattr_lane_smoke: tests/measure/getattr_lane_smoke.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/measure/lsm_index_smoke: tests/measure/lsm_index_smoke.c $(LIB) src/kv/kv_lsm_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -Isrc/kv -o $@ $< $(LIB) $(LDFLAGS)

# Offline query-cache scale benchmarks (docs/status/2026-10/query-cache-closure-20261010.md).
tests/measure/bench_query_disk_scale: tests/measure/bench_query_disk_scale.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/measure/bench_query_disk_concurrent: tests/measure/bench_query_disk_concurrent.c tests/measure/bench_query_disk_scale.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

blake3-bench: $(BLAKE3_OBJS) src/bench/blake3_bench.o FORCE
	$(CC) $(CFLAGS) $(INCLUDES) \
		-o blake3-bench tools/blake3-bench.c src/bench/blake3_bench.o $(BLAKE3_OBJS) $(LDFLAGS)

clean:
	rm -f $(COMMON_OBJS) $(SERVER_OBJS) $(CLIENT_OBJS) $(BENCH_CLIENT_OBJ) $(BENCH_STORE_OBJS) $(MGMT_OBJ)
	rm -f src/sim/sim.o src/sim/sim_raft.o src/sim/sim_ctrl.o src/sim/sim_txn.o src/sim/sim_ns.o src/sim/sim_sess.o src/sim/sim_dir.o src/sim/sim_lock.o src/sim/sim_disk.o src/sim/opid.o
	rm -f $(LIB) $(META_LIB) efsd efsd-meta efs-fuse efs-bench efs-kv-bench efs-meta-inspect efs-mgmt blake3-bench
	rm -f tests/live/k201_committed_read tests/test_k88_chunk_hints tests/perf/tcp_rdma/xprt_bench tests/faults/fault_sim tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/mapttl-client tests/faults/mapttl_ops.o tests/faults/fullwait-client tests/faults/fullwait_write.o tests/faults/fullwait_delegation.o tests/faults/fullwait_fuse_write.o tests/faults/fullwait_append.o tests/faults/test_follower_bound tests/faults/test_reduce_scan_unlocked tests/faults/test_kv_compact_crash tests/faults/efsd tests/faults/efsd-cap128 tests/nodirect_fs tests/k598_dispatch.inc tests/test_store_overwrite_rmsg.o
	rm -rf tests/faults/server tests/faults/kv
	rm -f $(TEST_BINS) tests/test_put_storage_fence tests/test_put_seq_floor tests/test_put_stream_sweep tests/test_put_upload_server tests/test_put_orphan_server
	rm -f tests/test_ba_delete_accounting tests/test_ba_upload_retire
	rm -f tests/test_data_commit tests/test_data_commit_index tests/test_k490_lost_copy tests/test_k490_member_mark tests/measure/*_smoke tests/measure/bench_query_disk_scale tests/measure/bench_query_disk_concurrent
	rm -f .build_id.stamp

# Pattern-specific, so every build of these files gets its ISA flag: deps/blake3/ and the K416 fault-unit copy.
%blake3_sse2.o: ISA_FLAGS = -msse2
%blake3_sse41.o: ISA_FLAGS = -msse4.1
%blake3_avx2.o: ISA_FLAGS = -mavx2 -maes
%blake3_avx512.o: ISA_FLAGS = -mavx512f -mavx512vl

src/client/bufpool.o: src/client/buf_memory_limit.h

%.o: %.c
	$(CC) $(CFLAGS) $(INCLUDES) $(ISA_FLAGS) -c -o $@ $<

tests/test_bench_latency: tests/test_bench_latency.c src/bench/latency.h
	$(CC) $(CFLAGS) -o $@ $<

# Manual K439 regression, expected red until the corresponding repair.
.PHONY: test-k439-manual
test-k439-manual:
	python3 tests/live/k439_discard_wait.py

# Linux/FUSE only: owns private stores and mounts, never the existing cluster.
.PHONY: test-gc-live
GC_MODE ?= direct
GC_ARGS ?= --posix
test-gc-live: all
	python3 tests/live/gc_reclamation.py --mode $(GC_MODE) $(GC_ARGS)

tests/test_put_ticket.o: tests/live/ticket_probe_mutation.h

tests/test_put_ticket: tests/test_put_ticket.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

tests/test_k122_late_report: tests/test_k122_late_report.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

tests/test_put_orphan: tests/test_put_orphan.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

src/server/store.o src/server/storage_roots.o src/server/efsd.o src/bench/store.o src/bench/storage_roots.o: src/server/storage_roots.h

# Both sides must rebuild together when GET checksum provenance changes.
src/server/handler.o src/server/storage_roots.o src/bench/storage_roots.o: include/efs/store.h

# The synthetic scripts are file bytes, embedded without running queries.
src/client/commands/source.h: src/client/commands/command.py src/client/commands/embed.py
	python3 src/client/commands/embed.py
$(CLIENT_OBJS): src/client/commands/source.h include/efs/command_path.h

# Native programs share one help renderer and option reference.
$(SERVER_OBJS) $(CLIENT_OBJS) $(BENCH_CLIENT_OBJ) $(BENCH_STORE_OBJS) $(MGMT_OBJ): include/efs/cli_help.h

tests/test_k005_unregistered_units: tests/test_k005_unregistered_units.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

tests/test_namespace_session: tests/test_namespace_session.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

tests/test_k591_rec_mark_order: tests/test_k591_rec_mark_order.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_k591_rec_mark_order.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_txn_resolve_faults: tests/test_txn_resolve_faults.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

# Internal I/O fault regression compiles the actual disk-cache implementation.
src/meta/query_disk.o tests/test_query_disk_io: src/meta/query_disk_incremental.h src/meta/query_disk_budget.h
tests/test_query_disk_io: src/meta/query_disk.c src/meta/query_disk.h

# Independent production storage-session barrier, including syscall failures.
tests/test_put_storage_fence: tests/test_put_storage_fence.c src/server/put_fence.c src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

# K133: per-stream sequence floor of a storage member (real certificates, real lock).
tests/test_k340_first_write: tests/test_k340_first_write.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/store_nvme.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_k391_restart_upload: tests/test_k391_restart_upload.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/store_nvme.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -ffunction-sections -fdata-sections -Wl,--gc-sections -o $@ $< src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB) $(LDFLAGS)

tests/test_put_seq_floor: tests/test_put_seq_floor.c src/server/put_fence.c src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k504_first_drive: tests/test_k504_first_drive.c src/server/put_fence.c src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

# K435 mounted regressions for ended sessions and restart collection.
.PHONY: test-k435-manual
test-k435-manual: all tests/faults/efsd
	python3 tests/live/k435_ended_sessions.py
	python3 tests/test_k435_ended_sessions.py

# Manual K380 regression on a private cluster, expected red pending repair.
.PHONY: test-k380-manual
test-k380-manual: efs-fuse efs-mgmt tests/faults/efsd
	python3 tests/live/k380_reclaim_rebuild.py

# K670 requires a private three-member fixture. Run by name outside the timed lists.
.PHONY: test-k670-manual
test-k670-manual: efsd efs-bench
	python3 tests/test_k670_bench_ok.py

.PHONY: test-k486-manual
test-k486-manual: all tests/faults/efsd
	python3 tests/test_k486_other_copies.py

# K140: stream certificate sweep (real files, real lock); mutants: scripts/evidence/k140/k140_mutants.py.
tests/test_put_stream_sweep: tests/test_put_stream_sweep.c src/server/put_fence.c src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

tests/test_put_upload_server: tests/test_put_upload_server.c src/server/put_upload.c src/server/put_fence.c include/efs/put_upload.h include/efs/put_ticket.h src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

# K490: a proof that finds a published copy lost marks its slot.
tests/test_k490_member_mark: tests/test_k490_member_mark.c tests/test_put_upload_server.c src/server/put_upload.c src/server/put_fence.c include/efs/put_upload.h include/efs/put_ticket.h src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

# D31 member side: real put_orphan.c and storage floor; mock authority and disk.
tests/test_put_orphan_server: tests/test_put_orphan_server.c src/server/put_orphan.c src/server/put_fence.c include/efs/put_ticket.h src/server/server_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

# Keep the original manual target alongside the repaired unit in test.
.PHONY: red-k467
red-k467: tests/k467_setattr.py
	python3 $<

# Manual red C cases, outside the test, test-long and test-slow gates.
MANUAL_RED_C += tests/k479_damaged.c
.PHONY: red-k479
red-k479: tests/k479_damaged.c src/client/progress.c src/client/degraded_reason.c
	@out=$$(mktemp -d "$${TMPDIR:-/tmp}/k479.XXXXXXXX") && \
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o "$$out/unit" $^ -lpthread && "$$out/unit"

# K464 stays manual until the fsync mark contributes to the mount total.
.PHONY: red-k464
red-k464: tests/k464_degraded.c
	@out=$$(mktemp -d "$${TMPDIR:-/tmp}/k464.XXXXXXXX") && \
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o "$$out/unit" $< src/client/progress.c src/client/degraded_reason.c -lpthread && "$$out/unit"

tests/test_data_commit tests/test_data_commit_index tests/test_k490_lost_copy: %: %.c tests/test_data_commit.c src/client/data_commit.c src/client/progress.c src/client/progress.h src/client/client_internal.h include/efs/protocol.h src/client/degraded_reason.c src/client/degraded_reason.h
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< src/client/progress.c src/client/degraded_reason.c -lpthread
# Publication coalescing is shared by the real worker and its policy gate.
src/server/raft_host.o tests/test_query_refresh: src/server/query_refresh.h src/server/query_export_lease.h
src/server/read_proof.o: src/server/read_index_pair_remote.h
src/server/raft_host.o src/server/group_view.o src/server/read_proof.o: src/server/group_view.h src/server/group_view_impl.h
src/server/raft_host.o src/server/read_proof.o: src/server/read_proof.h src/server/read_proof_impl.h src/server/read_proof_host.h
src/server/raft_host.o: src/server/write_prof.h src/server/apply_ring.h
src/server/raft_host.o src/server/kv_rebuild.o src/server/efsd.o: src/server/kv_rebuild.h

# Ticket wire changes must rebuild both endpoints and their actual handler.
src/client/put_upload.o src/server/put_upload.o src/server/handler.o: include/efs/put_upload.h include/efs/put_ticket.h
tests/test_kv_snapshot_tail: src/kv/kv_seg.c src/kv/kv_lsm_internal.h

src/meta/query_catalog.o src/meta/query_disk.o tests/test_query_disk_io: src/meta/query_build_time.h





# K407: includes src/kv/kv_lsm.c so its MANIFEST stdio calls can be redirected; links the rest from $(LIB).
tests/test_kv_manifest_open: tests/test_kv_manifest_open.c src/kv/kv_lsm.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k503_merge: tests/test_k503_merge.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

# K503: counts every allocation of one image export; includes src/kv/kv_lsm.c to build the view.
tests/test_k503_export_memory: override LDFLAGS += -Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -Wl,--wrap=strdup -Wl,--wrap=free
tests/test_k503_export_memory: tests/test_k503_export_memory.c src/kv/kv_lsm.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_kv_seg_open_errno: tests/test_kv_seg_open_errno.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k580_flush_error: override LDFLAGS += -Wl,--wrap=calloc -Wl,--wrap=fsync -Wl,--wrap=pthread_create -Wl,--wrap=malloc -Wl,--wrap=efs_txn_key_exclusive
tests/test_k580_flush_error: tests/test_k580_flush_error.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_kv_reader_gate: tests/test_kv_reader_gate.c src/kv/kv_lsm.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

# Compaction crash recovery (K24). The EFS_FAULT_COMPACT_DIE exit exists only
# behind EFS_FAULTS; this binary compiles its own kv_compact.c with the gate
# on, so a plain build of $(LIB) and the daemons never carries the hook.
tests/faults/test_kv_compact_crash: tests/faults/test_kv_compact_crash.c src/kv/kv_compact.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -o $@ $< src/kv/kv_compact.c $(LIB) $(LDFLAGS)

# Daemon tests with server fault hooks: K1/R4 and T2 shutdown
# (EFS_FAULT_SHUTDOWN_*), the K33 interruption and GC hooks
# (EFS_FAULT_MEMBER_EXIT, EFS_FAULT_GC_DISABLE) and packer crash points
# (EFS_FAULT_PACK_CRASH), the B6 unavailable destination
# (EFS_FAULT_DEST_FILE) and the KV size hooks (EFS_FAULT_MEMTABLE_BYTES,
# EFS_FAULT_L0_BYTES, D4). The hooks exist only behind EFS_FAULTS; this daemon
# compiles every server source and the KV LSM and compactor with the gate on
# (linked ahead of $(LIB), so the archive's plain copies are not used), so
# ./efsd never carries them. Named efsd: the stop script only signals an efsd.
FAULT_SERVER_OBJS = $(patsubst src/server/%.c,tests/faults/server/%.o,$(SERVER_SRCS))
FAULT_KV_OBJS = tests/faults/kv/kv_lsm.o tests/faults/kv/kv_compact.o tests/faults/kv/kv_wal.o
# K389: raft_host.c (fault build) calls efs_raft_fault_cap/ceiling, which exist only in a fault-built raft.c.
FAULT_RAFT_OBJS = tests/faults/raft/raft.o tests/faults/raft/raft_disk.o
# A8: dir_layout.c reads EFS_FAULT_DIR_SPREAD_MIN only with the gate on.
FAULT_META_OBJS = $(patsubst src/meta/%.c,tests/faults/meta/%.o,$(META_APPLY_SRCS) src/meta/dir_layout.c)
tests/faults/server/%.o: src/server/%.c src/server/server_internal.h $(wildcard src/server/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -c -o $@ $<
# K36/B6: the KV compaction crash and small-memtable hooks (kv_compact.c,
# kv_lsm.c) are FAULT_KV_OBJS above, linked ahead of $(LIB).
tests/faults/kv/%.o: src/kv/%.c src/kv/kv_lsm_internal.h src/kv/kv_candidates.h $(wildcard include/efs/*.h)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -c -o $@ $<
# Same override pattern for raft_disk.c (EFS_FAULT_SNAP_BYTES): compiled with
# the gate and linked ahead of $(LIB) so the fault daemon's symbols win.
tests/faults/raft/%.o: src/raft/%.c src/raft/raft_disk_internal.h $(wildcard include/efs/*.h)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -c -o $@ $<
tests/faults/meta/%.o: src/meta/%.c $(wildcard src/meta/meta_apply/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -c -o $@ $<

# Narrow symlink failure probe: only the namespace object has fault hooks.
tests/faults/symlink_namespace.o: src/client/efs_fuse/namespace.c $(wildcard src/client/efs_fuse/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client/efs_fuse -c -o $@ $<
tests/faults/symlink-client: tests/faults/symlink_namespace.o $(filter-out src/client/efs_fuse/namespace.o,$(CLIENT_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -o $@ $^ $(LDFLAGS) $(FUSE_LIBS)

# Reply-loss probe: enable only inode RPC faults, leaving normal client intact.
tests/faults/symlink_rpc.o: src/client/inode_rpc.c src/client/metadata_read_route.h $(wildcard src/client/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -Isrc/client -c -o $@ $<
tests/faults/symlink-replay-client: tests/faults/symlink_rpc.o $(filter-out src/client/inode_rpc.o,$(CLIENT_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -o $@ $^ $(LDFLAGS) $(FUSE_LIBS)

# K21/K146 flock probe: the admission-refusal hook (inode_rpc.c) and the retry-worker hold (efs_fuse/open.c) only.
tests/faults/flock_open.o: src/client/efs_fuse/open.c $(wildcard src/client/efs_fuse/*.h) $(wildcard src/client/*.h) $(wildcard src/client/commands/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client/efs_fuse -c -o $@ $<
tests/faults/flock-client: tests/faults/symlink_rpc.o tests/faults/flock_open.o $(filter-out src/client/inode_rpc.o src/client/efs_fuse/open.o,$(CLIENT_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -o $@ $^ $(LDFLAGS) $(FUSE_LIBS)

# K185 probe: only the mapping-freshness window (ops.c) has the fault hook.
tests/faults/mapttl_ops.o: src/client/ops.c $(wildcard src/client/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -Isrc/client -c -o $@ $<
tests/faults/mapttl-client: tests/faults/mapttl_ops.o $(filter-out src/client/ops.o,$(CLIENT_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -o $@ $^ $(LDFLAGS) $(FUSE_LIBS)

# K176: write.c's fault hooks, all off without their variables; EFS_FAULT_FULL_WAIT_MS shortens the full verdict wait.
tests/faults/fullwait_write.o: src/client/write.c $(wildcard src/client/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -Isrc/client -c -o $@ $<
# The metadata-read hold spans write.c and the second shared-view check.
tests/faults/fullwait_delegation.o: src/client/efs_fuse/delegation.c $(wildcard src/client/efs_fuse/*.h) $(wildcard src/client/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client/efs_fuse -c -o $@ $<
# K388: the hold before a WRITE request is admitted.
tests/faults/fullwait_fuse_write.o: src/client/efs_fuse/write.c $(wildcard src/client/efs_fuse/*.h) $(wildcard src/client/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client/efs_fuse -c -o $@ $<
tests/faults/fullwait_append.o: src/client/efs_fuse/append.c $(wildcard src/client/efs_fuse/*.h) $(wildcard src/client/*.h) $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client/efs_fuse -c -o $@ $<
tests/faults/fullwait-client: tests/faults/fullwait_write.o tests/faults/fullwait_delegation.o tests/faults/fullwait_fuse_write.o tests/faults/fullwait_append.o tests/faults/flock_open.o $(filter-out src/client/write.o src/client/efs_fuse/delegation.o src/client/efs_fuse/write.o src/client/efs_fuse/open.o src/client/efs_fuse/append.o,$(CLIENT_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -o $@ $^ $(LDFLAGS) $(FUSE_LIBS)

# K414: the declaration reply hook (EFS_FAULT_HOLD_DECLARE_FILE) is in protocol.c, which the fault daemon takes from
# the gated copy below, linked ahead of $(LIB).
FAULT_COMMON_OBJS = tests/faults/common/protocol.o
tests/faults/common/%.o: src/common/%.c $(wildcard include/efs/*.h)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -c -o $@ $<
tests/faults/efsd: $(FAULT_SERVER_OBJS) $(FAULT_KV_OBJS) $(FAULT_RAFT_OBJS) $(FAULT_META_OBJS) $(FAULT_COMMON_OBJS) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(FAULT_SERVER_OBJS) $(FAULT_KV_OBJS) $(FAULT_RAFT_OBJS) $(FAULT_META_OBJS) $(FAULT_COMMON_OBJS) $(LIB) $(LDFLAGS)
# K395: the fault daemon with a connection cap of 128, for the unit that fills it with busy uploads.
tests/faults/server/efsd-cap128.o: src/server/efsd.c .build_id.stamp
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 -DEFS_SERVER_MAX_CONNS=128 $(INCLUDES) -c -o $@ $<
tests/faults/efsd-cap128: tests/faults/server/efsd-cap128.o $(FAULT_SERVER_OBJS) $(FAULT_KV_OBJS) $(FAULT_RAFT_OBJS) $(FAULT_META_OBJS) $(FAULT_COMMON_OBJS) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(filter-out tests/faults/server/efsd.o,$(FAULT_SERVER_OBJS)) $(FAULT_KV_OBJS) $(FAULT_RAFT_OBJS) $(FAULT_META_OBJS) $(FAULT_COMMON_OBJS) $(LIB) $(LDFLAGS)
# Task W: exercise the parked real LSM compactor, not a plain library whose
# fault hook is compiled out. Reuse the daemon's fault KV object overrides.
tests/faults/test_follower_bound: tests/test_follower_bound.c $(FAULT_KV_OBJS) $(LIB) .build_id.stamp
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -o $@ $< $(FAULT_KV_OBJS) $(LIB) $(LDFLAGS)
# K175: the coordinator must be asked outside a KV view; the accessor is a fault hook.
tests/faults/test_reduce_scan_unlocked: tests/test_reduce_scan_unlocked.c tests/test_tmpdir.h $(FAULT_KV_OBJS) $(LIB) .build_id.stamp
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(INCLUDES) -o $@ $< $(FAULT_KV_OBJS) $(LIB) $(LDFLAGS)

FAULT_META_SERVER_OBJS = $(filter-out $(patsubst src/server/%.o,tests/faults/server/%.o,$(META_EXCLUDED)),$(FAULT_SERVER_OBJS)) tests/faults/server/storage_none.o
tests/faults/efsd-meta: $(FAULT_META_SERVER_OBJS) $(FAULT_KV_OBJS) $(FAULT_RAFT_OBJS) $(FAULT_META_OBJS) $(FAULT_COMMON_OBJS) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(FAULT_META_SERVER_OBJS) $(FAULT_KV_OBJS) $(FAULT_RAFT_OBJS) $(FAULT_META_OBJS) $(FAULT_COMMON_OBJS) $(LIB) $(LDFLAGS)

META_UNIT_BINS = tests/test_d173_identity tests/test_d173_wire tests/test_d173_data_gate \
                 tests/test_d173_delegation tests/test_d173_discovery_mode \
                 tests/test_d173_tool_refusal tests/test_d173_hello
.PHONY: test-meta-only
# Run only these offline units. No client, daemon, socket listener or mount.
# Do not expand the live list, a wrapper or another suite from this target.
# Stop on the first failure. A missing test must fail the target.
test-meta-only: $(META_LIB) $(META_UNIT_BINS)
	@set -e; for unit in $(META_UNIT_BINS); do echo "Running $$unit"; ./$$unit; done
	python3 -B tests/test_d173_refusal_table.py
	python3 -B tests/live/d173_salt_retry.py
	python3 -B tests/live/d173_boundary.py --library $(META_LIB)
	EFS_TEST_LIBEFS=$(META_LIB) python3 -B tests/live/d173_inspect.py --check-reader
	@echo 'PASS 11 offline metadata units'

# The cluster matrix also exercises the ordinary client. Keep it separate.
.PHONY: test-meta-live
# Select only the named mount-free cases in tests/live/d173_meta_list.py.
# Never expand another suite or take a go-ahead from wrapper text.
# Run sequentially on the booked host and require proof of each state.
test-meta-live: efsd efsd-meta tests/faults/efsd tests/faults/efsd-meta efs-mgmt efs-bench efs-meta-inspect
	python3 tests/live/d173_meta_list.py $(META_ARGS)


src/kv/kv_lsm.o src/kv/kv_wal.o src/kv/kv_compact.o src/kv/kv_seg.o: src/kv/kv_lsm_internal.h
src/kv/kv_lsm.o: src/kv/kv_candidates.h





# Incremental query changes must not fall back solely at 1,025 inode IDs.
tests/test_query_delta: tests/test_query_delta.o $(LIB)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

# meta_apply.h structs are shared by every runtime consumer; rebuild them all so
# an incremental build cannot retain an old struct ABI.
$(COMMON_OBJS) $(SERVER_OBJS) $(CLIENT_OBJS) $(MGMT_OBJ) $(BENCH_CLIENT_OBJ) $(BENCH_STORE_OBJS): include/efs/meta_apply.h



src/server/raft_host.o: src/server/publication_session_fast.h src/server/status_batch.h
src/common/request_receipt.o src/server/read_proof.o src/server/raft_host.o: include/efs/condclock.h
# W155 request receipts (server table, client resolve, receipt query wire).
src/common/request_receipt.o src/server/raft_host.o src/server/handler.o src/client/inode_rpc.o src/client/write.o: include/efs/request_receipt.h include/efs/protocol.h
# Read-only pinned snapshot audit; isolated real-LSM fixtures only.
tests/test_retained_namespace_audit: tests/test_retained_namespace_audit.c tests/retained_namespace_audit.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

# Broad subtree queries share the bounded immutable-KV traversal.
src/meta/query_catalog.o src/meta/query_disk.o: src/meta/query_walk.h
# Profiler launches and child retirement share one implementation.
src/server/efsd.o $(CLIENT_OBJS) src/client/efs_bench.o: src/common/recorder_start.h src/common/recorder_stop.h

.PHONY: test-rdma-message
test-rdma-message:
	@bin=$$(mktemp "$${TMPDIR:-/tmp}/efs-rdma-message.XXXXXX"); trap 'rm -f "$$bin"' EXIT; \
	$(CC) -std=c99 -O2 -g -Wall -Wextra -Werror -Iinclude tests/test_rdma_message.c src/common/rdma_message.c -pthread -o "$$bin" && "$$bin"

test: test-rdma-message
test: test-apply-wait

# efs-kv-bench smoke run (W/K361): the binary `make tsan-check` rebuilds with TSan.
test: test-kv-bench
test-kv-bench: efs-kv-bench
	python3 tests/test_kv_bench_smoke.py
.PHONY: test-kv-bench

# make test-long: tests that wait on real deadlines, start daemons or
# processes, inject faults or carry heavy workloads (1 s or more each on an
# 8-core host). Not part of `make test`, the fast unit suite; `make test-all`
# runs both and is what the gates run.
.PHONY: test-long test-all
# Isolated K122 retained-close qualification. Each mounted history uses a fresh cluster.
.PHONY: k122-retained-check
k122-retained-check: efsd efs-fuse efs-mgmt tests/faults/efsd tests/test_put_ticket tests/test_session
	./tests/test_put_ticket
	./tests/test_session
	python3 tests/test_w155_report_resolve.py
	python3 tests/test_k171_progress.py
	K122_RETAINED_CASE=unlink-before python3 tests/test_k122_retained.py
	K122_RETAINED_CASE=unlink-after python3 tests/test_k122_retained.py
	K122_RETAINED_CASE=late-live python3 tests/test_k122_retained.py
	K122_RETAINED_CASE=late-dead python3 tests/test_k122_retained.py

.PHONY: k122-retained-cleanup-check
k122-retained-cleanup-check: efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client
	python3 tests/test_k122_retained_cleanup.py
	K122_RETAINED_CASE=free python3 tests/test_k122_retained.py

test-long: all $(TEST_SPECIAL_BINS) test-fault-units tests/test_k503_export_memory
	python3 tests/test_k531_superseded_puts.py
	K531_POOL=1 python3 tests/test_k531_superseded_puts.py
	K531_POOL=1 K531_TWO=1 python3 tests/test_k531_superseded_puts.py
	K531_POOL=1 K531_MANY=1 python3 tests/test_k531_superseded_puts.py
	K531_SPANS=1 python3 tests/test_k531_superseded_puts.py
	K531_RACE=1 python3 tests/test_k531_superseded_puts.py
	K531_TAKEN=1 python3 tests/test_k531_superseded_puts.py
	K531_OTHER=1 python3 tests/test_k531_superseded_puts.py
	K531_OTHER=1 K531_SAMEFILE=1 python3 tests/test_k531_superseded_puts.py
	K531_OTHER=1 K531_SPANPASS=1 python3 tests/test_k531_superseded_puts.py
	./tests/test_k503_export_memory late
	python3 tests/test_k102_join_bad_block.py
	python3 tests/test_k102_join_bad_block.py leads
	python3 tests/test_k102_join_bad_block.py rebuild
	python3 tests/test_k102_join_rebuild_refused.py
	python3 tests/test_k102_join_bad_block.py full
	python3 tests/test_k102_join_leader_other_group.py
	python3 tests/test_k102_join_row_eio.py
	python3 tests/test_k102_join_row_eio.py rebuild
	python3 tests/test_k102_join_row_eio.py wal
	python3 tests/test_k548_three.py
	python3 tests/test_k548_three.py resync
	python3 tests/test_k102_join_segment_guard.py
	python3 tests/test_put_quota_reclaim.py
	python3 tests/test_k176_full_store.py
	python3 tests/test_k510_truncate_wire.py
	python3 tests/test_k423_burst_space.py
	python3 tests/test_k457_eio_mounted.py
	python3 tests/test_k395_member_allowance.py
	python3 tests/test_k395_busy_uploads.py
	python3 tests/test_k201_mounted.py
	python3 tests/test_k201_mounted.py dropped
	python3 tests/test_k218_utimens_concurrent.py
	python3 tests/test_k201_mounted.py window tail
	python3 tests/test_k403_write_latch.py
	python3 tests/test_k403_cells.py
	python3 tests/test_k474_base_lost.py
	python3 tests/test_k190_unmount_hold.py
	python3 tests/test_k190_size_past_refused.py killed-units killed-single killed-sparse inside-units inside-single extend-units shrunk-single resend-units resend-single over-units over-single shared
	python3 tests/test_k190_size_past_refused.py dead-single
	python3 tests/test_k217_dropped_read.py
	python3 tests/test_k217_shapes.py
	python3 tests/test_k201_forced_unmount.py
	python3 tests/test_k201_twoends.py
	python3 tests/test_k207_otrunc_writer.py
	python3 tests/test_bench_published.py
	./tests/faults/test_follower_bound --stalled-compactor
	python3 tests/test_decoder_refusal.py
	python3 tests/test_shutdown_blocked_io.py
	python3 tests/test_w153_formation.py
	python3 tests/test_mkfs_salt_race.py
	python3 tests/test_k498_unformed_inbox.py
	python3 tests/test_k498_init_once.py
	python3 tests/test_k548_rebuild.py
	python3 tests/test_k33_autoid.py
	python3 tests/test_k33_client_view.py
	python3 tests/test_k33_interrupt.py
	python3 tests/test_k33_join_retry.py
	python3 tests/test_k33_payload.py
	python3 tests/test_k37_segment_rebuild.py
	python3 tests/test_k41_packer_placement.py
	python3 tests/test_k38_protection_now.py
	python3 tests/test_k185_read_truncate.py
	python3 tests/test_k187_held_read_grow.py
	python3 tests/test_k195_read_unflushed_truncate.py
	python3 tests/test_read_own_bytes.py
	python3 tests/test_k212_append_read.py
	python3 tests/test_k188_flush_after_truncate.py
	python3 tests/test_k188_held_append.py rewrite
	python3 tests/test_k188_held_append.py cut
	python3 tests/test_k388_model.py
	python3 tests/test_k388_order.py
	python3 tests/test_k608_rename_parents.py
	python3 tests/test_k188_held_append.py open closed stale-cut lost relen held
	python3 tests/test_k191_late_reserve.py
	python3 tests/test_k191_failed_append.py
	python3 tests/test_k171_halted_leader_abandon.py
	python3 tests/test_k171_cap_removed.py slow
	python3 tests/test_k171_close_slow_put.py
	python3 tests/test_k363_rebuild_bad_source.py
	python3 tests/test_k146_unlock_refused_window.py
	python3 tests/test_k166_after_rmdir.py
	python3 scripts/evidence/k161/mkdir_create_loop.py
	python3 tests/test_k252_mounted.py
	python3 tests/test_k249_close_slot_put.py
	python3 tests/test_k135_refused_full_put.py
	python3 tests/test_k383c_recovery_hold.py
	EFS_B_PHASES=grow-a python3 tests/test_b_geometry.py
	EFS_B_PHASES=grow-b python3 tests/test_b_geometry.py
	EFS_B_PHASES=full python3 tests/test_b_geometry.py
	python3 tests/test_k33_seed_loss.py
	python3 tests/test_k33_bookkeeping.py
	python3 tests/test_k34_stop_put.py
	python3 tests/test_k42_peer_stop_open.py
	python3 tests/test_k129_idle_appender.py
	python3 tests/test_k129_dead_appender.py
	python3 tests/test_k137_shared_append.py
	python3 tests/test_k137_foreign_hold.py
	python3 tests/test_k142_ordered_wait.py
	python3 tests/test_k114_false_cut.py truncate
	python3 tests/test_k114_false_cut.py append
	python3 tests/test_k114_false_cut.py create
	python3 tests/test_k114_false_cut.py chmod
	python3 tests/test_k114_false_cut.py utimens
	python3 tests/test_k114_false_cut.py xattr
	python3 tests/test_k114_false_cut.py flock
	python3 tests/test_k120_flock_resend.py parked
	python3 tests/test_k120_flock_resend.py granted
	python3 tests/test_k120_flock_resend.py leader
	python3 tests/test_k146_flock_release_retry.py
	python3 tests/test_k21_flock_admission.py
	python3 tests/test_k226_lock_release_mounted.py
	python3 tests/test_k226_waiter_owed_mounted.py
	python3 tests/test_k235_ofd_release_mounted.py
	python3 tests/test_k228_setlkw_open.py
	python3 tests/test_k227_partial_unlock_mounted.py
	python3 tests/test_k392_mounted.py
	python3 tests/test_k432_k425_mounted.py k432
	python3 tests/test_k431_fenced_stop.py
	python3 tests/test_k299_recovery_void.py
	python3 tests/test_k452_stop_leaderless.py
	python3 tests/test_k432_k425_mounted.py k425 50
	python3 tests/test_k432_k425_mounted.py lazy
	python3 tests/test_k566_exit_log_mounted.py
	python3 tests/test_k432_k425_mounted.py race 20
	python3 tests/test_k237_again_wait.py
	python3 tests/test_k236_cross_mount.py --members 6 --fence-receipt
	python3 tests/test_k236_cross_mount.py --failed-shared-write
	python3 tests/test_k236_cross_mount.py --failed-shared-append
	python3 tests/test_k236_cross_mount.py --recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier
	python3 tests/test_k236_cross_mount.py --cancel-stat --worker-pressure --open-pressure --independent-recall --lost-access-reply --metadata-revision
	python3 tests/test_k236_cross_mount.py --fence-receipt-restart
	python3 tests/test_k384_fenced_overwrite.py
	python3 tests/test_k236_cross_mount.py --concurrent-shared-writes
	python3 tests/test_k236_cross_mount.py
	python3 tests/test_k236_cross_mount.py --contended-recall
	python3 tests/test_k236_cross_mount.py --created-lost-reply --created-first-flush --created-commits
	python3 tests/test_k236_cross_mount.py --created-window-peer
	python3 tests/test_k236_cross_mount.py --stat-beside-creates
	python3 tests/test_k236_cross_mount.py --own-barrier
	python3 tests/test_k236_cross_mount.py --reopen
	python3 tests/test_k236_cross_mount.py --parked-open
	python3 tests/test_p4_attach_after_recall.py
	python3 tests/test_k240_report_no_id.py
	python3 tests/test_k171_exit_overwrite.py
	python3 tests/test_k190_wave.py none
	python3 tests/test_k190_wave.py prepare
	python3 tests/test_k190_wave.py decide
	python3 tests/test_k190_wave.py resolve
	python3 tests/test_k190_wave.py park
	python3 tests/test_k190_wave.py proto
	python3 tests/test_k190_wave.py lost
	python3 tests/test_k190_wave.py skew
	python3 tests/test_k190_dead_set.py prepare-truncate
	python3 tests/test_k190_dead_set.py prepare-pwrite
	python3 tests/test_k190_dead_set.py commit
	python3 tests/test_k190_split.py split-live
	python3 tests/test_k190_split.py split-dead
	python3 tests/test_k190_split.py stale-live
	python3 tests/test_k190_split.py stale-dead
	python3 tests/test_k190_split.py stale-sets-dead
	python3 tests/test_k122_late_report.py
	python3 tests/test_k122_late_report.py two
	python3 tests/test_k122_late_report.py delta
	python3 tests/test_k122_late_report.py two-delta
	python3 tests/test_k122_late_report.py control
	python3 tests/test_k122_same_chunk.py
	python3 tests/test_k122_same_chunk.py 4k-same
	python3 tests/test_k122_same_chunk.py 4k-disjoint
	python3 tests/test_k122_same_chunk.py multi8
	python3 tests/test_k122_same_chunk.py multi8-1w
	python3 tests/test_k122_same_chunk.py multi2
	python3 tests/test_k121_pin_recovery.py
	python3 tests/test_k121_dup_entry.py
	python3 tests/test_k121_unlink_link.py
	python3 tests/test_k121_client_refresh.py
	python3 tests/test_k126_victim.py
	python3 tests/test_smoke_symlink.py
	python3 tests/test_k126_client_refresh.py unlink
	python3 tests/test_k126_client_refresh.py rename
	python3 tests/test_k126_rename_guard.py
	python3 tests/test_k149_rename_stale_victim.py
	python3 tests/test_k221_rename_unlinked_dest.py
	python3 tests/test_k131_rename_open.py
	python3 tests/test_k231_open_unlinked.py cases
	python3 tests/test_k231_open_unlinked.py rebind
	python3 tests/test_k231_open_unlinked.py driver
	python3 tests/test_k231_open_unlinked.py hardlink-driver
	python3 tests/test_k171_idle_kick.py
	python3 tests/test_k128_utimens_writer.py
	python3 tests/test_k128_writer_stall.py
	python3 tests/test_k338_hidden_write.py
	python3 tests/test_renamed_truncate_live.py
	python3 tests/test_k206_namespace_live.py
	python3 tests/test_k114_read_sites_live.py getchunks
	python3 tests/test_k114_read_sites_live.py query
	python3 tests/test_k114_read_sites_live.py mkdir
	K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py commit
	K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py report
	K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py reportrewrite
	python3 tests/test_k130_rewrite_after_span.py
	python3 tests/test_k130_leader_change.py
	python3 tests/test_k441_lock_release.py
	python3 tests/test_k441_stop_close.py
	python3 tests/test_k005_fenced_mutations.py
	python3 tests/test_k225_patched_image.py
	python3 tests/test_k133_orphan_bodies.py
	python3 tests/test_k150_live_collect.py
	python3 tests/test_k42_reap_owed.py
	python3 tests/test_k062_shrink_regrow.py
	python3 tests/test_k54_member_down_fence.py
	python3 tests/test_k54_member2_unmount.py
	python3 tests/test_k168_hint_down.py
	python3 tests/test_k205_forward_cut.py
	python3 tests/test_k205_prepare_stopped.py
	python3 tests/test_k205_utimens_stopped.py
	python3 tests/test_k205_write_stopped.py
	python3 tests/test_k204_pin_finish.py
	python3 tests/test_k211_append_beside.py
	python3 tests/test_k211_turn_content.py
	python3 tests/test_k204_own_marks.py
	python3 tests/test_k209_late_prepare.py
	python3 tests/test_k109_stalled_member_unmount.py
	python3 tests/test_k106_accept_starved.py handover
	python3 tests/test_k398_reformat.py
	python3 tests/test_k398_six_member.py
	python3 tests/test_k398_fsync_mounted.py
	python3 tests/test_k398_mount_beside.py
	python3 tests/test_efsd_cap_refusals.py
	python3 tests/test_k38_shared_chunk_pressure.py --clients 1 --writers 48
	python3 tests/test_stop_progress.py
	python3 tests/test_operator_workflows.py
	python3 tests/test_member_limit.py
	EFS_B6_MODES=down python3 tests/test_b6_unavailable.py
	EFS_B6_MODES=refuse python3 tests/test_b6_unavailable.py
	EFS_B6_MODES=full python3 tests/test_b6_unavailable.py
	python3 tests/test_stop_blocked_stderr.py
	python3 tests/test_pack_dup_candidate.py
	python3 tests/test_pub_unit_forward_abort.py
	python3 tests/test_k152_double_stale.py
	python3 tests/test_k43_coordinator_kill.py
	python3 tests/test_k136_utimens_lanes.py
	python3 tests/test_k136_removed_parent.py
	python3 tests/test_k138_split_admission.py
	python3 tests/test_k154_foreign_retry.py cross unlink
	python3 tests/test_k154_foreign_retry.py cross rmdir
	python3 tests/test_k154_foreign_retry.py cross unlink txn
	python3 tests/test_k154_prepared_retry.py unlink
	python3 tests/test_k154_prepared_retry.py rmdir
	python3 tests/test_k184_create_stale.py
	python3 tests/test_k189_mkdir_exclusive.py
	python3 tests/test_k189_name_matrix.py root nested --families-ab
	python3 tests/test_k189_split_existing.py unlink:between rename:between link:prepared
	python3 tests/test_k189_commit_aborted.py unlink
	python3 tests/test_k193_kind_errnos.py
	python3 tests/test_k192_mknod_burst.py
	python3 tests/test_conn_idle_reap.py
	python3 tests/test_report_stepdown.py
	python3 tests/test_k148_dead_coordinator.py
	python3 tests/test_dir_ops_busy.py
	python3 tests/test_query_first_catalog.py
	python3 tests/test_client_processes.py
	python3 tests/test_k177_stop_window.py
	python3 tests/test_k157_stop_lock.py
	python3 tests/test_shutdown_stuck_worker.py
	python3 tests/test_read_proof_shutdown.py
	python3 tests/test_k36_recovery.py
	python3 tests/test_k110_barrier_history.py
	python3 tests/test_k494_empty_roots.py
	python3 tests/test_expiry_policy_live.py
	python3 tests/test_settings_listing.py
	python3 tests/test_k36_segment_recovery.py
	./tests/test_reclaim
	./tests/test_ba_delete_accounting
	./tests/test_ba_upload_retire put
	./tests/test_ba_upload_retire rebuild
	./tests/test_ba_upload_retire local-rebuild
	python3 tests/test_opid_admission.py
	EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta
	python3 tests/test_raft_ack_window.py
	python3 tests/test_k22_leader_admission.py
	python3 tests/test_w130_dir_fault.py
	python3 tests/test_k48_readdir.py
	python3 tests/test_k075_k048_migrate_set.py
	python3 tests/test_ao_readdir_live.py
	python3 tests/test_w166_authority.py
	python3 tests/test_k96_status_slots_live.py
	./tests/test_kv_lsm
	python3 tests/test_server_processes.py
	python3 tests/test_w125_harness.py
	./tests/test_append_transaction
	python3 tests/test_orcd_verify_resume.py
	./tests/test_kv_lsm_concurrent 4
	./tests/test_txn_retire
	python3 tests/test_d39_model.py --shard 0/3 --workers 3
	python3 tests/test_d39_model.py --shard 1/3 --workers 3
	python3 tests/test_d39_model.py --shard 2/3 --workers 3
	python3 tests/test_bench_cli.py
	python3 tests/test_bench_profile.py
	python3 tests/test_query_subtree_negative.py
	python3 tests/test_query_sort_peak_negative.py
	python3 tests/test_query_dirty_fallback_negative.py
	EFS_QUERY_DELTA_PARENTS=64 EFS_QUERY_DELTA_LANES=1 EFS_QUERY_DELTA_MULTI_LANES=1 ./tests/test_query_delta
	python3 tests/test_raft_rotate_stall.py
	python3 tests/test_leak_gate.py
	python3 tests/test_sanitizer_gate.py
	python3 tests/test_sanitizer_run.py
	python3 tests/test_append_sequence.py
	./tests/test_store_durability
	python3 tests/test_storage_root_inventory.py
	python3 tests/test_efs_commands.py
	python3 tests/test_client_memory.py
	python3 tests/test_storage_principles.py
	python3 tests/test_session_latch_tsan.py
	./tests/test_kv_insertion_buffer
	python3 tests/test_make_test_summary_runner.py
	./tests/test_query_disk_io
	./tests/test_query_disk_io dirty-ascending
	./tests/test_query_disk_io dirty-descending
	./tests/test_query_disk_io dirty-mixed
	./tests/test_query_disk_io dirty-deep
	./tests/test_raft_store
	./tests/test_meta_apply
	python3 tests/test_put_retry_budget.py
	python3 tests/test_put_retry_budget.py two_full
	python3 tests/test_put_retry_budget.py two_full_held
	python3 tests/test_put_retry_budget.py one_down_one_full
	python3 tests/test_put_retry_budget.py two_stopped
	python3 tests/test_put_retry_budget.py two_stopped_flapping
	python3 tests/test_put_retry_budget.py flapping_forever
	python3 tests/test_put_retry_budget.py one_killed
	python3 tests/test_put_retry_budget.py writer_killed
	python3 tests/test_make_test_recipe.py
	python3 tests/test_stage_evict_lru.py
	python3 tests/test_create_retry_ack.py
	python3 tests/test_opid_refresh_ack.py
	python3 tests/test_apply_ring.py
	python3 tests/test_posix_phase_trace.py

# -rdynamic: the test names kv_seg_last_key on its stack to know which read to fail
tests/test_k543_lastkey_fault: tests/test_k543_lastkey_fault.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -rdynamic -Wl,--wrap=pread -Wl,--wrap=malloc -Wl,--wrap=fsync -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k549_pair_merge: tests/test_k549_pair_merge.c $(LIB) src/kv/kv_lsm_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k543_overlap_line: tests/test_k543_overlap_line.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -rdynamic -Wl,--wrap=rename -Wl,--wrap=pread -Wl,--wrap=malloc -o $@ $< $(LIB) $(LDFLAGS)

# make test-slow: the test-long cells that take 95 s or more at eight copies at once, split off so test-long keeps its
# 1,750 s bound. Not part of `make test` or `make test-long`; `make test-all` runs all three, so nothing leaves the gate.
.PHONY: test-slow
test-slow: all $(TEST_SPECIAL_BINS) test-fault-units tests/test_k543_overlap_line tests/test_k506_wrap_len tests/test_k506_wrap_compact tests/test_k506_lastkey_fault tests/test_k507_apply_read tests/test_k507_apply_compact tests/test_k507_apply_time tests/test_k507_key_length tests/test_k543_lastkey_fault tests/test_k549_pair_merge
	python3 tests/test_readdir_large.py
	python3 tests/test_k631_replay_zeros.py
	./tests/test_k543_lastkey_fault
	./tests/test_k543_overlap_line
	python3 tests/test_append_prepared.py --mutations
	./tests/test_k506_wrap_len
	./tests/test_k506_wrap_compact
	./tests/test_k506_lastkey_fault
	./tests/test_k507_apply_read
	./tests/test_k507_apply_compact
	./tests/test_k507_apply_time
	./tests/test_k507_key_length
	./tests/test_k549_pair_merge
	python3 tests/test_k549_attach_halt.py
	python3 tests/test_k545_wal_failed_image.py
	python3 tests/test_k595_send_poll.py
	python3 tests/test_k594_send_copy.py
	python3 tests/test_k578_room.py
	python3 tests/test_k33_growth.py
	python3 tests/test_k35_fsync_degraded.py
	python3 tests/test_k121_late_entry.py
	python3 tests/test_k121_repack.py
	python3 tests/test_k208_shrink_beside_fsync.py
	python3 tests/test_mount_silent_member.py
	python3 tests/test_k38_shared_chunk_pressure.py
	EFS_B6_MODES=slow python3 tests/test_b6_unavailable.py
	python3 tests/test_d4_progress.py
	python3 tests/test_pump_logging.py
	python3 tests/test_k510_open_trunc_behaviour.py
	python3 tests/test_k510_truncate_caller.py
	python3 tests/test_k510_stale_resize_loop.py
	python3 tests/test_k510_handler_receipt.py
	python3 tests/test_d4_plateau.py
	python3 tests/test_k136_replica_digest.py
	python3 tests/test_e3_catchup.py 3
	python3 tests/test_e3_catchup.py 4
	python3 tests/test_e3_catchup.py 5
	python3 tests/test_w159_apply_wait.py
	python3 tests/posix/posix_expiry.py --private
	python3 tests/test_k22_snapshot_import.py
	python3 tests/test_k507_damaged_member.py
	python3 tests/test_k507_damaged_member.py live
	python3 tests/test_k548_mounted.py
	python3 tests/test_k548_mounted.py down
	python3 tests/test_k548_mounted.py resync
	python3 tests/test_k668_stale_read.py
	python3 tests/test_k675_fence_wake.py
	python3 tests/test_k559_read_retry.py
# K416: the fault-build units and harnesses. Its own fault libefs.a in FAULT_UNITS_DIR, never the plain $(LIB), so
# a case behind EFS_FAULTS cannot be skipped silently. FAULT_UNITS_DIR and FAULT_UNITS_EXTRA (e.g. -fsanitize=thread,
# with its own LDFLAGS and a separate dir) give the tsan run. The target needs EFS_STORE_ROOT (the run's store
# directory, per the store rules): tests/test_fault_units.py refuses to run without it.
	python3 tests/test_k121_late_truncate.py slow
	python3 tests/test_k121_late_truncate.py fenced
	python3 tests/test_k121_late_truncate.py session
	python3 tests/test_k121_late_truncate.py overwrite
	python3 tests/test_k121_fwd.py
	python3 tests/test_k121_decision_rows.py
FAULT_UNITS_DIR ?= tests/faults/units
FAULT_UNITS_EXTRA ?=
FAULT_UNITS_LIB = $(FAULT_UNITS_DIR)/libefs.a
FAULT_UNITS_OBJS = $(patsubst %.o,$(FAULT_UNITS_DIR)/%.o,$(COMMON_OBJS))
# -MMD -MP: each object depends on every header it includes, private src/*.h too (kv_lsm_internal.h and so on).
$(FAULT_UNITS_DIR)/%.o: %.c $(wildcard include/efs/*.h) .build_id.stamp
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(FAULT_UNITS_EXTRA) $(INCLUDES) $(ISA_FLAGS) -MMD -MP -c -o $@ $<
-include $(FAULT_UNITS_OBJS:.o=.d)
$(FAULT_UNITS_LIB): $(FAULT_UNITS_OBJS)
	ar rcs $@ $^
$(FAULT_UNITS_DIR)/test_raft: tests/test_raft.c $(FAULT_UNITS_LIB)
	$(CC) $(CFLAGS) -DEFS_FAULTS=1 $(FAULT_UNITS_EXTRA) $(INCLUDES) -MMD -MP -o $@ $< $(FAULT_UNITS_LIB) $(LDFLAGS)
-include $(FAULT_UNITS_DIR)/test_raft.d
.PHONY: test-fault-units
# The runner reads K416_CC and K416_CPPFLAGS from the environment (no defaults): the build's compiler and its include and
# -D flags, not EFS_FAULTS (the runner sets it itself). Target-specific exports keep the recipe line constant.
comma := ,
# -D values with quotes (the build id, version and time strings) are left out: they do not change what test_raft.c
# compiles to, and their quoting cannot pass through the recipe. The filter is by syntax: a future quoted define that
# gates a test_* function must be added to this filter, or that case is dropped from the required set.
K416_CPPFLAGS := $(INCLUDES) $(foreach f,$(filter -D%,$(CFLAGS)),$(if $(or $(findstring ",$(f)),$(findstring $(comma),$(f)),$(findstring EFS_FAULTS,$(f))),,$(f)))
test-fault-units: export K416_CC := $(CC)
test-fault-units: export K416_CPPFLAGS := $(K416_CPPFLAGS)
test-fault-units: $(FAULT_UNITS_DIR)/test_raft tests/faults/efsd efs-mgmt efs-fuse $(FAULT_UNITS_LIB)
	python3 tests/test_fault_units.py
	python3 tests/test_startup_signal.py
	python3 tests/test_fault_linked.py $(FAULT_UNITS_LIB)

# Everything the fault-build tests (G part 2) need, in one command and in a tree of their own.
ifneq ($(filter fault-gate-bins,$(MAKECMDGOALS)),)
ifneq ($(filter-out fault-gate-bins,$(MAKECMDGOALS)),)
$(error fault-gate-bins runs alone: it builds `all` again in a second make, and two makes writing one tree truncate each other's files)
endif
endif
.PHONY: fault-gate-bins
fault-gate-bins:
	$(MAKE) EFS_FAULTS=1 all tests/faults/efsd tests/faults/fullwait-client $(FAULT_UNITS_LIB) $(FAULT_UNITS_DIR)/test_raft

test-all: test test-long test-slow

# FUSE passthrough that refuses O_DIRECT (test_direct_io_required.py, D42).
tests/nodirect_fs: tests/nodirect_fs.c
	$(CC) $(CFLAGS) $(FUSE_CFLAGS) -o $@ $< $(FUSE_LIBS)

# Read routing hints must rebuild the production fragment selector.
src/client/read.o: src/client/read_peer_order.h

tests/test_kv_block_hash: src/kv/kv_seg.c src/kv/kv_lsm_internal.h
tests/test_kv_seg_bloom: tests/test_kv_seg_bloom.c src/kv/kv_seg.c src/kv/kv_lsm_internal.h $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(LIB) $(LDFLAGS)

tests/measure/kv_block_hash_smoke: tests/measure/kv_block_hash_smoke.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

# Files-engine directory barriers share only pre-barrier namespace mutations.
src/server/store.o src/bench/store.o tests/test_store_durability tests/test_verification_matrix: src/server/directory_sync_group.h
src/server/storage_roots.o src/bench/storage_roots.o tests/test_store_durability tests/test_verification_matrix: src/server/storage_stripe.h
# W125 packed segment format, codec and lifetime ledger.
tests/test_fragment_layout: tests/test_fragment_layout.c src/common/fragment_layout.c include/efs/fragment_layout.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(filter %.c,$^) $(LDFLAGS)

tests/test_small_segment: tests/test_small_segment.c src/data/erasure.c include/efs/erasure.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_small_segment.c src/data/erasure.c
src/common/frag_record.o src/common/packed_segment.o src/common/pack_ledger.o src/meta/pack_mapping.o: include/efs/byteorder.h
src/common/frag_record.o: include/efs/frag_record.h
src/server/store.o src/server/segment_store.o src/bench/store.o: include/efs/frag_record.h src/server/storage_roots.h
src/common/packed_segment.o: include/efs/packed_segment.h include/efs/erasure.h
src/common/pack_ledger.o: include/efs/pack_ledger.h include/efs/packed_segment.h
src/meta/pack_mapping.o: include/efs/pack_mapping.h include/efs/pack_ledger.h include/efs/meta_apply.h include/efs/kv_key.h include/efs/kv_lsm.h
tests/test_b_geometry tests/test_frag_record tests/test_packed_segment tests/test_pack_ledger tests/test_pack_ledger_recovery tests/test_pack_switch tests/test_pack_candidate_alive tests/test_packed_reader tests/test_pack_validate_once tests/test_segment_reply tests/test_sum_sizes: %: %.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $^ $(LDFLAGS)

tests/test_child_vec_index: override LDFLAGS += -Wl,--wrap=realloc -Wl,--wrap=calloc
tests/test_txn: override LDFLAGS += -Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=memset
tests/test_kv_seg_stdio: override LDFLAGS += -Wl,--wrap=malloc -Wl,--wrap=setvbuf -Wl,--wrap=fsync
tests/test_kv_snap_import: override LDFLAGS += -Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -Wl,--wrap=free
# Compiles the real raft_host.c in this TU, like tests/decoders/apply; --wrap lets the
# test cancel an import from inside its open and see that the pass takes h->mu before its export.
tests/test_snap_import_pump tests/test_k664_import_stamp: override LDFLAGS += -Wl,--wrap=fdatasync -Wl,--wrap=calloc -Wl,--wrap=efs_kv_import_step -Wl,--wrap=efs_kv_import_open -Wl,--wrap=efs_kv_lsm_flush -Wl,--wrap=pthread_mutex_lock -Wl,--wrap=efs_raft_snap_imported -Wl,--wrap=efs_raft_apply_failed -Wl,--wrap=efs_raft_request_resync -Wl,--wrap=efs_raft_resync_pending -Wl,--wrap=efs_raft_applied -Wl,--wrap=efs_raft_snap_index -Wl,--wrap=efs_raft_voters -Wl,--wrap=efs_raft_role -Wl,--wrap=efs_raft_snap_import_drop -Wl,--wrap=efs_kv_lsm_sync_now -Wl,--wrap=pthread_cond_wait -Wl,--wrap=efs_raft_term -Wl,--wrap=efs_raft_commit -Wl,--wrap=efs_raft_leader -Wl,--wrap=efs_raft_read_round -Wl,--wrap=efs_raft_read_pending -Wl,--wrap=efs_raft_read_index -Wl,--wrap=efs_raft_read_context -Wl,--wrap=efs_raft_read_quorum -Wl,--wrap=efs_raft_read_proven -Wl,--wrap=fsync -Wl,--wrap=efs_raft_recv_batch -Wl,--wrap=efs_raft_allow_campaign -Wl,--wrap=efs_raft_step_down
tests/test_snap_import_pump: tests/test_snap_import_pump.c tests/test_snap_import_host.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_snap_import_pump.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_k664_import_stamp: tests/test_k664_import_stamp.c tests/test_snap_import_pump.c tests/test_snap_import_host.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_k664_import_stamp.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_snap_cut_unsynced: override LDFLAGS += -Wl,--wrap=fsync -Wl,--wrap=fdatasync -Wl,--wrap=efs_raft_log_new_bytes
tests/test_snap_cut_unsynced: tests/test_snap_cut_unsynced.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_snap_cut_unsynced.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_snap_offered_unsynced: override LDFLAGS += -Wl,--wrap=fsync -Wl,--wrap=fdatasync -Wl,--wrap=efs_raft_log_new_bytes
tests/test_snap_offered_unsynced: tests/test_snap_offered_unsynced.c tests/test_snap_cut_unsynced.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_snap_offered_unsynced.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_snap_import_host: override LDFLAGS += -Wl,--wrap=efs_kv_import_open -Wl,--wrap=efs_kv_lsm_flush -Wl,--wrap=pthread_mutex_lock -Wl,--wrap=fsync
tests/test_snap_import_host: tests/test_snap_import_host.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_snap_import_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
# K507: the real host_apply over a damaged segment.
tests/test_k506_wrap_len: tests/test_k506_wrap_len.c $(LIB) src/kv/kv_lsm_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

# -rdynamic: the test names kv_seg_last_key on its stack to know which read to fail
tests/test_k506_lastkey_fault: tests/test_k506_lastkey_fault.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -rdynamic -Wl,--wrap=pread -Wl,--wrap=malloc -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k507_apply_read: tests/test_k507_apply_read.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k507_apply_compact: tests/test_k507_apply_compact.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -Wl,--wrap=pread -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k507_apply_time: tests/test_k507_apply_time.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -Wl,--wrap=pread -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k507_key_length: tests/test_k507_key_length.c $(LIB) src/kv/kv_lsm_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k506_wrap_compact: tests/test_k506_wrap_compact.c $(LIB) src/kv/kv_lsm_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

tests/test_k507_damaged_apply: tests/test_k507_damaged_apply.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_k507_damaged_apply.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_k507_damaged_apply: override LDFLAGS += -Wl,--wrap=pread
tests/test_wal_failed_halt: tests/test_wal_failed_halt.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_wal_failed_halt.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_wal_failed_halt: override LDFLAGS += -Wl,--wrap=fsync -Wl,--wrap=fdatasync -Wl,--wrap=efs_telemetry_log -Wl,--wrap=pread
tests/test_wal_failed_three: tests/test_wal_failed_three.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/test_wal_failed_three.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)
tests/test_wal_failed_three: override LDFLAGS += -Wl,--wrap=fsync -Wl,--wrap=fdatasync
tests/test_kv_compact_manifest_view: override LDFLAGS += -Wl,--wrap=fsync
# The wrap holds the fold at its first input row, before it takes its output number.
tests/test_kv_fold_reopen: override LDFLAGS += -Wl,--wrap=kv_seg_iter_next
tests/test_kv_manifest_order tests/test_kv_fold_reopen: src/kv/kv_lsm_internal.h

tests/test_directory_sync_group: tests/test_directory_sync_group.c src/server/directory_sync_group.h
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< -lpthread

# Task C: the deterministic replay is fast; sustained sanitized mutation runs
# are an explicit gate, never hidden inside make test.
.PHONY: decoder-bins decoder-check
decoder-bins: tests/decoders/check
tests/decoders/check: tests/decoders/check.c src/server/discovery.c src/server/member_store.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/decoders/check.c src/server/discovery.c src/server/member_store.c $(LIB) $(LDFLAGS)
decoder-check:
	python3 scripts/decoder_check.py

# Task D: the 15-minute accelerated endurance run is its own gate, outside
# the W160 test-all target.
.PHONY: test-soak
test-soak: all $(TEST_SPECIAL_BINS)
	python3 tests/test_soak.py

decoder-bins: tests/decoders/apply
tests/decoders/efsd.o: src/server/efsd.c src/server/server_internal.h
	$(CC) $(CFLAGS) $(INCLUDES) -Dmain=efs_decoder_unused_daemon_main -c -o $@ $<
tests/decoders/apply: tests/decoders/apply.c src/server/raft_host.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ tests/decoders/apply.c tests/decoders/efsd.o $(filter-out src/server/efsd.o src/server/raft_host.o,$(SERVER_OBJS)) $(LIB) $(LDFLAGS)

# Shared primitives participate in incremental rebuilds too.
$(COMMON_OBJS) $(SERVER_OBJS) $(CLIENT_OBJS): include/efs/byteorder.h
src/sim/sim_raft.o src/server/raft_host.o: include/efs/meta_setattr_command.h
src/kv/kv_mem.o src/kv/kv_snap.o src/kv/kv_lsm.o src/kv/kv_compact.o src/kv/kv_seg.o src/kv/kv_wal.o: src/kv/kv_order.h

# FIN accounting is shared by RDMA diagnostics and the real-socket regression.
src/common/rdma.o tests/test_tcp_counts: src/common/tcp_counts.h

# Real TCP caller for the read-proof shutdown gate; inherit sanitizer flags.
tests/test_read_proof_shutdown_client: tests/live/read_proof_shutdown_client.c $(LIB)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB) $(LDFLAGS)

$(COMMON_OBJS) $(SERVER_OBJS) $(CLIENT_OBJS): include/efs/metrics.h

# Isolated unlock diagnostics; no services, mounts or remote execution.
.PHONY: test-unlock-diagnostics
test-unlock-diagnostics:
	python3 scripts/evidence/unlock-refusal/check.py
	python3 -O scripts/evidence/unlock-refusal/check.py
	python3 scripts/evidence/unlock-refusal/test_classification.py
	python3 -O scripts/evidence/unlock-refusal/test_classification.py

.PHONY: test-enomem-contracts-local
test-enomem-contracts-local:
	python3 scripts/evidence/enomem-admission/test_readiness.py
	python3 scripts/evidence/enomem-admission/test_campaign_contract.py
	python3 scripts/evidence/enomem-admission/test_namespace_proof.py
	python3 scripts/evidence/enomem-admission/test_retirement.py
	python3 scripts/evidence/enomem-admission/test_workload_result.py

.PHONY: test-enomem-diagnostic-local
test-enomem-diagnostic-local:
	@set -e; for test in scripts/evidence/enomem-admission/test_*.py; do python3 "$$test"; python3 -O "$$test"; done
