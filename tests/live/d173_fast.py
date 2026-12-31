#!/usr/bin/env python3
"""D173 restricted Linux comparison. Run from the root of each built checkout.

make -j12 test-bins
make --no-print-directory --eval='review-fast: ; @python3 /path/to/d173_fast.py /data1/efs/runs/RUN/fast' review-fast

Use one new output directory for each checkout. Keep this driver identical on
both sides. Only reviewed, exact argv are executable. The dry plan and catalogue
can exclude a case, never add one. No server, client mount, network listener,
shell recipe, or full-suite verdict. The two optional split checks are separate.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time


# Direct units. Socket fixtures here use local socket pairs or stub calls.
BINARIES = """
d173_identity d173_wire d173_data_gate d173_delegation d173_discovery_mode d173_tool_refusal
d173_hello apply_wait fence_view wire data kv query_policy query_catalog query_disk
query_refresh name_index store_overwrite directory_sync_group put_ticket k122_late_report
put_orphan store_gc k340_first_write k393_why k462_drive_spread k393_clock_writer
k393_clock_peer iostats_snapshot writer_routing kv_snapshot_tail kv_seg_index kv_seg_bloom
kv_block_hash mtime_barrier session_owned_capture session_fence_guard publication_session
publication_ack pub_stage k208_old_epoch_set k211_pin_claim publication_recovery txn
append_receipt append_cleanup append_interleave retained_namespace_audit
lane_bootstrap_recovery raft sim txn_resolve_faults shared_primitives namespace_session
k005_unregistered_units session erasure frag_record fragment_layout sum_sizes small_segment
packed_segment pack_ledger pack_ledger_recovery pack_switch pack_candidate_alive
packed_reader segment_reply child_vec_index crc32 kv_seg_stdio kv_snap_import
snap_import_host snap_import_pump snap_cut_unsynced snap_offered_unsynced
kv_compact_manifest_view kv_manifest_order kv_manifest_open kv_seg_open_errno
k503_export_memory k503_merge k507_damaged_apply wal_failed_halt wal_failed_three
kv_fold_reopen pack_validate_once kv_reader_gate placement b_geometry membership lock
stage_evict wb_interface open_interface find_res_interface put_window_interface group_view
append_queue read_proof hardlink_alias k176_full_verdict expiry put_storage_fence
put_stream_sweep put_upload_server put_orphan_server data_commit data_commit_index
k490_lost_copy k490_member_mark telemetry
""".split()

# Source slices, compile-and-run fixtures and assertions over local inputs.
# In particular, do not add the live versions of the K114 cases, the D173
# wrapper startup tests, K293 or the direct I/O passthrough.
PYTHON = """
heartbeat_shutdown k102_take_over_101 k457_eio_unit put_sync_commit_roots store_tls
shutdown_bounded k545_halted_member reap_fairness k423_band storage_fence_members
storage_capacity k176_full_ask k176_flush_park d173_refusal_table d173_full_member_only
live_protocol_version env_inventory err_values fuse_worker_options kv_kind_unique
declaration_gate_handler kv_mem_batch_work kv_prefix_worker kv_mtab_batch kv_key_prefix
kv_flush_thread kv_compact_no_wait kv_snap_growth kv_leader_pressure kv_wal_faults
k584_raft_replay_durable receive_persist raft_log_entries raft_pending_reads raft_read_probe
raft_read_admission raft_slow_sync raft_sync_rotation raft_replay_reads raft_append_offsets
host_outbox host_inbox host_checkpoint host_retire host_pending_entries checkpoint_worker
host_batch_handoff host_durable_dispatch propose_hold_ownership k367_beat k367_retract
k395_member_types k545_reads_refused k545_attach_fail_reader k545_image_refused
k546_undecided_waits k546_walk_cut k546_hidden_row k546_hidden_store k546_row_serve
k546_resolve_between k546_segment_absent query_path_linear query_page_barriers
query_root_refusals query_stats_snapshot query_snapshot_failover query_capture_retry
query_page_sessions query_policy_forward query_target_route query_callback_affinity
txn_prepare_batch txn_prepare_batch_create txn_prepare_batch_link txn_prepare_batch_rename
txn_apply_exact txn_apply_retry txn_batch_apply txn_batch_mixed status_index_bounds
metadata_read_route metadata_retry_budget namespace_admission_rounds namespace_authority
mkdir_admission_apply session_combined_group mgmt_session_routing lease_edge_rpc
create_errors committed_directory_stage create_retry_identity open_lease gc_verdict
retired_messages node_left_refused pack_budget gc_backlog_idle gc_fragment_backlog
gc_inode_fanout gc_reap_shutdown trunc_gc_fairness storage_fence_retry session_finish_retry
session_revoke_parallel applied_interval cursor_checkpoint applied_cursor k497_second_copy
k497_report_unformed k378_rebuild_reply deferred_close_route k165_drop_faults k165_pin_source
k165_rename_stale_pause readindex_operation readindex_completion readindex_publish
readindex_pair readindex_tickets readindex_admission readindex_coalescer readindex_result
readindex_remote_pair host_view_spin read_waiters k510_setattr_resend k510_truncate_attr
k167_victim_lease_recheck k167_truncate_estale k167_setattr_estale k335_decided_lock
apply_unsupported
""".split()

CASES = (
    'store_gc unlimited',
    'k580_flush_error sweep',
    'k580_flush_error drain',
    'meta_apply test_k114_truncate_identity',
    'meta_apply test_k122_stamp_survives',
    'meta_apply test_k121_truncate_precond test_k121_session_at_apply test_k121_guard '
    'test_k121_window_open test_k121_unlink_guard',
    'txn test_decision_item',
    'append_transaction k114',
    'find_res_interface close_is_not_refused_at_fetch_limit',
)
READ_SITES = 'getchunks query pinned report mkdir bounded view'.split()
FAST = (['./tests/test_' + t for t in BINARIES + list(CASES)] +
        ['python3 tests/test_' + t + '.py' for t in PYTHON] +
        ['python3 tests/test_k114_read_sites.py ' + t for t in READ_SITES])
SPLIT = ('python3 tests/test_storage_root_inventory.py', './tests/test_ba_delete_accounting')

# All reviewed recursive make test lines expand to a single, literal subtarget.
# GNU Make normally executes them even with -n. Replace MAKE with the no-op
# shell builtin, and ask the same dry run to print those subtargets directly.
CHILDREN = set("""
test-fence-read test-fence-view test-dirty-ranges test-writer-ranges
test-wb-recovery test-wb-runtime test-stop-control test-lookup-walk
test-fold-observation test-create-errors test-report-pressure
""".split())


def catalogue():
    groups = {}
    for line in Path('tests/budgets.tsv').read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        fields = line.split('\t')
        if len(fields) >= 5:
            groups[fields[0]] = fields[4]
    return groups


def plan(out, env):
    makefile = Path('Makefile').read_text()
    nested = set(re.findall(r'^\t\$\(MAKE\) (test-[a-z-]+)$', makefile, re.M))
    # A new compound or always-rebuild recursive recipe needs human inspection before
    # even a dry run. The other recursive targets (check, sanitize-check,
    # test-faults) are outside the fast target and never requested.
    block = makefile.split('\ntest: all ', 1)[1].split('\n\n', 1)[0]
    if (not nested <= CHILDREN or re.search(r'^\t[@-]*\+', makefile, re.M)
            or any('$(MAKE)' in line and line.strip() not in
                   {'$(MAKE) ' + n for n in CHILDREN} for line in block.splitlines())):
        raise ValueError('unreviewed recursive or always-rebuild Make command')
    with (out / 'plan.log').open('xb') as log:
        p = subprocess.run(['make', '-n', '--no-print-directory', 'MAKE=:', 'test',
                            *sorted(nested)], env=env, stdout=log, stderr=subprocess.STDOUT,
                           timeout=120)
    if p.returncode:
        raise ValueError('dry plan failed, see plan.log')
    return set((out / 'plan.log').read_text(errors='replace').splitlines())


def environment(out):
    # Inherit Make's libfuse path, not test-specific fault, sanitizer or
    # executable overrides, recursive --eval options, or caller scratch.
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LOGNAME', 'LANG',
                                      'LD_LIBRARY_PATH', 'PKG_CONFIG_PATH')
           if k in os.environ}
    env.update(TMPDIR=str(out / 'tmp'), EFS_STORE_ROOT=str(out / 'stores'),
               EFS_EVIDENCE_PORTS='24200-24259', EFS_TEST_KEEP_WORK='1',
               EFS_TRANSPORT='tcp', PYTHONDONTWRITEBYTECODE='1')
    return env


def invoke(command, out, stem, env):
    # No command or argument comes from the plan or from user input.
    argv = command.split()
    binary = Path(argv[1] if argv[0] == 'python3' else argv[0])
    if not binary.is_file() or binary.is_symlink():
        return 'NOTRUN', 'missing or linked test'
    if argv[0] != 'python3' and not os.access(binary, os.X_OK):
        return 'NOTRUN', 'not executable'
    scratch = out / 'tmp' / stem
    stores = out / 'stores' / stem
    scratch.mkdir()
    stores.mkdir()
    logfile = out / 'logs' / (stem + '.log')
    with logfile.open('xb') as log:
        try:
            p = subprocess.Popen(argv, env=dict(env, TMPDIR=str(scratch), EFS_STORE_ROOT=str(stores)),
                                 stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            return 'NOTRUN', str(exc)
        try:
            rc = p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            # A session contains just this unit and its compiler or fixture.
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
            return 'FAIL', 'timeout 120s'
    text = logfile.read_text(errors='replace')
    if rc in (3, 77) or re.search(r'(?im)\bNOTRUN\b|\bSKIP(?:PED)?\b[: (]|'
                                  r'\bskipped=[1-9]|^Ran 0 tests\b|\bnot run\b', text):
        return 'NOTRUN', 'skip or unexecuted case (exit %d)' % rc
    if rc and re.search(r'(?im)fatal error: .*: No such file|ModuleNotFoundError|'
                        r'FileNotFoundError|cannot find -l|error while loading shared libraries|'
                        r'libefs: .*does not exist|Package .* was not found', text):
        return 'NOTRUN', 'missing dependency (exit %d)' % rc
    if rc or re.search(r'(?m)^(FAIL|FAILED|ERROR)(?:\b|:)', text):
        return 'FAIL', 'exit %d' % rc
    return 'PASS', '-'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--split', action='store_true', help='also run the two offline split probes')
    opts = parser.parse_args()
    out = opts.output.resolve()
    if not re.fullmatch(r'/data1/(?:efs/runs|[0-9]{2})/[\w.-]+(?:/[\w.-]+)+', str(out)):
        parser.error('output must be a new directory under a named private run on /data1')
    if sys.platform != 'linux' or os.geteuid() == 0:
        parser.error('Linux, ordinary login only')
    if 'MAKELEVEL' not in os.environ or not os.getenv('PKG_CONFIG_PATH'):
        parser.error('invoke from Make with the pinned build environment')
    out.mkdir()
    for name in ('logs', 'tmp', 'stores'):
        (out / name).mkdir()
    env = environment(out)
    groups = catalogue()
    selected = [('test', cmd) for cmd in FAST]
    if opts.split:
        selected.extend(('split', cmd) for cmd in SPLIT)
    excluded = sorted(cmd for cmd, group in groups.items() if group == 'test' and cmd not in FAST)
    (out / 'excluded.tsv').write_text('command\treason\n' +
        ''.join(cmd + '\toutside reviewed list\n' for cmd in excluded))
    unavailable = ''
    try:
        for tool in ('cc', 'make', 'python3'):
            if not shutil.which(tool):
                raise ValueError('missing ' + tool)
        if not Path('libefs.a').is_file():
            raise ValueError('missing libefs.a')
        recipe = plan(out, env)
    except (IndexError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        recipe, unavailable = set(), str(exc)

    tally = Counter()
    with (out / 'results.tsv').open('x', buffering=1) as report:
        print('group\tcommand\tstatus\tseconds\tlog\treason', file=report)
        for index, (group, cmd) in enumerate(selected):
            stem = '%04d' % index
            start = time.monotonic()
            if unavailable:
                result, why = 'NOTRUN', unavailable
            elif groups.get(cmd) != ('test' if group == 'test' else 'test-long'):
                result, why = 'NOTRUN', 'absent from this build’s catalogue or changed target'
            elif group == 'test' and cmd not in recipe:
                result, why = 'NOTRUN', 'absent from make -n test'
            else:
                result, why = invoke(cmd, out, stem, env)
            log = Path('logs') / (stem + '.log')
            print(group, cmd, result, '%.3f' % (time.monotonic() - start),
                  log if (out / log).exists() else '-', ' '.join(why.split()), sep='\t', file=report)
            tally[group, result] += 1
            if result != 'PASS':
                print(result, cmd, why, flush=True)
    with (out / 'counts.tsv').open('x') as summary:
        print('group\tPASS\tFAIL\tNOTRUN\tunselected', file=summary)
        for group in ('test', 'split') if opts.split else ('test',):
            line = '\t'.join([group] + [str(tally[group, r]) for r in ('PASS', 'FAIL', 'NOTRUN')]
                             + [str(len(excluded)) if group == 'test' else '-'])
            print(line, file=summary)
            print(line)
    if any(count for (group, r), count in tally.items() if r == 'FAIL'):
        return 1
    return 77 if any(count for (group, r), count in tally.items() if r == 'NOTRUN') else 0


if __name__ == '__main__':
    sys.exit(main())
