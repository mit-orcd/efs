#!/usr/bin/env python3
"""No stack frame in the transaction and namespace sources may outgrow its measured size.

efsd threads have a 1 MB stack (EFSD_THREAD_STACK). Raising EFS_TXN_VALUE_MAX
to 4095 made EFS_TXN_PREPARE_MAX 9,120 and EFS_TXN_RECORD_MAX ~4,700, which
silently grew two stack locals: `struct res_acc` in efs_txn_resolve (243 KB,
now heap) and `struct host_command_cohort` (eight inline PREPAREs, ~73 KB each,
two of them live in a MKDIR; now 2,560 bytes per slot). Each source is compiled
with the Makefile's own compiler and CFLAGS plus -fstack-usage, and every
function's frame is compared with LIMITS: the frame measured on devel plus a
small margin (a table of function, measured, limit). A function not in the
table gets the file's default. A new 73 KB local in MKDIR or host_txn_commit_ex
therefore fails. Mutants: the accumulator back on the stack, and full-size
cohort slots, must each be refused.

Requires gcc (-fstack-usage). clang has no per-function stack report and
ignores -Werror=frame-larger-than, so under any other compiler this prints
NOTRUN with that reason and exits 0.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
# source -> (default limit for a function not in FRAMES, {function: (measured, limit)})
DEFAULT = {'src/meta/txn.c': 8192, 'src/server/raft_host.c': 8192, 'src/server/handler.c': 8192,
           'src/client/inode_rpc.c': 8192, 'src/kv/kv_snap.c': 8192, 'src/mgmt/efs_mgmt.c': 8192}
FRAMES = {  # gcc 11, x86-64, project CFLAGS; limit = measured rounded up to 1 KB, plus 1 KB
    'src/meta/txn.c': {
        'efs_txn_prepare_excl_batch': (15424, 17408),
        'efs_txn_drop': (11616, 13312),
        'res_cb': (10864, 12288),
        'efs_txn_prepare_excl': (9952, 11264),
    },
    'src/server/raft_host.c': {
        # K182: hardened gcc 15 (Ubuntu default) measures 12,344, over this file's margin on 10,272
        'server_raft_host_rename_at': (10272, 13312),
        'host_query_thread': (103920, 105472),
        'server_raft_host_rmdir': (80752, 81920),
        'server_raft_host_readdir': (72368, 73728),
        'host_send': (65696, 67584),
        'drain_inbox': (62720, 64512),
        'host_pending_reads': (29936, 31744),
        'host_report_once': (25208, 26624),
        'host_stamp_lanes': (22320, 23552),  # gcc 14 on intel1 (K342): owns the BOOTSTRAP_LANE cohort and 64 references
        'host_txn_commit_ex': (24912, 26624),
        'host_pub_unit_abort': (24800, 26624),
        'host_resize_resolve_at': (24304, 25600),
        'server_raft_host_mkdir': (23664, 25600),
        'host_txn_recover_pass': (23552, 24576),
        'host_unlink_txn': (6872, 8192),  # wave 261: its PREPARE phase and the cohort moved to host_unlink_txn_prepare
        'host_unlink_txn_prepare': (21152, 22528),  # gcc 11 on node9900 (wave 261): owns the PREPARE cohort (20.6 KB) and the references
        'host_rename_txn_prepare': (21648, 23552),
        'host_link_txn_prepare': (21104, 22528),  # gcc 11 on node9900 (wave 264): owns the PREPARE cohort and eight references
        'host_append_close_batched': (22464, 23552),
        'host_append_prune_batched': (22416, 23552),
        'host_resolve_caught_up': (21808, 23552),
        'host_hashed_create_txn': (4944, 6144),  # wave 265: its PREPARE phase and the cohort moved to host_create_txn_prepare
        'host_create_txn_prepare': (21664, 23552),  # gcc 11 on node9900 (wave 265): owns the PREPARE cohort and 32 references
        'host_expiry_update_txn': (21360, 22528),
        'host_gc_expiry_pass': (21008, 22528),
        'host_gc_close_retire_batch': (20960, 22528),
        'server_raft_host_link': (20320, 21504),
        'host_dir_migrate_txn': (19696, 21504),
        'server_raft_host_submit': (19024, 20480),
        'apply_pack_cmd': (18544, 20480),
        'host_prep_value': (17456, 19456),
        'server_raft_host_getchunks': (14704, 16384),
        'server_raft_host_start': (12976, 14336),
        'server_raft_host_lane_bootstrap': (12752, 14336),
        'host_ug_pin': (12128, 13312),
        'host_pub_unit_commit': (11808, 13312),
        'host_pub_unit_stage': (10624, 12288),
        'host_append_prepare_ref.constprop': (10320, 12288),
        'host_append_reserve_prepare': (10320, 12288),
        'host_mtime_prepare': (10320, 12288),
        'host_append_batch_prepare': (10304, 12288),
        'host_create_ex': (9648, 11264),
        'host_prep': (9264, 11264),
        'host_prep_raw': (9248, 11264),
        'host_prep_async.constprop': (9216, 10240),
        'host_prep_async': (9232, 10240),  # gcc 11 on node9900 (wave 261): no longer cloned once host_unlink_txn_prepare passes a reference
        'host_snap_export_pass': (8496, 10240),
        'host_snap_import_pass': (8368, 10240),
    },
    'src/server/handler.c': {
        'server_handle_conn': (100368, 102400),
    },
    'src/client/inode_rpc.c': {
        'efs_client_rpc_xattr': (20992, 22528),
    },
    'src/mgmt/efs_mgmt.c': {
        # K182: hardened gcc (-fstack-protector-strong) measures 9,104, over this file's margin on 6,992
        'cmd_status': (6992, 10240),
        'cmd_settings': (16608, 18432),
        'cmd_raft_create': (8992, 10240),
    },
}
made = subprocess.run(['make', '-s', '-f', 'Makefile', '-f', '-', 'print-flags'], cwd=root, input=
                      'print-flags:\n\t@:\n$(info $(CC))\n$(info $(CFLAGS) $(INCLUDES))\n', capture_output=True, text=True)
assert made.returncode == 0, made.stderr
cc_line, flag_line = made.stdout.strip().split('\n', 1)
cc = shlex.split(os.environ.get('CC') or cc_line)
flags = shlex.split(flag_line)
ver = subprocess.run(cc + ['--version'], capture_output=True, text=True).stdout
if 'clang' in ver or 'gcc' not in ver.lower() and 'Free Software Foundation' not in ver:
    print('stack frames: NOTRUN (needs gcc -fstack-usage; compiler is %s)' % ver.split('\n')[0])
    sys.exit(0)


def frames(rel, text, d):
    """{function: bytes} for one source, from gcc's .su file."""
    os.makedirs(d)
    p = Path(d) / (Path(rel).stem + '.c')
    p.write_text(text)
    r = subprocess.run(cc + flags + ['-fstack-usage', '-I' + str(root / Path(rel).parent), '-c', str(p), '-o', str(p.with_suffix('.o'))],
                       cwd=root, capture_output=True, text=True)
    assert r.returncode == 0, (rel, r.stderr[-2000:])
    out = {}
    for line in p.with_suffix('.su').read_text().splitlines():
        name, n, _ = line.split('\t')
        out[name.split(':')[-1]] = max(int(n), out.get(name.split(':')[-1], 0))
    return out


def over(rel, fr):
    table = FRAMES.get(rel, {})
    # GCC may split a function into .part.N or .constprop.N clones or keep its original name.
    # All represent the same owner and retain its existing byte limit.
    return {f: n for f, n in fr.items()
            if n > table.get(f, table.get(re.sub(r'\.(part|constprop)(\.\d+)?$', '', f),
                                         (0, DEFAULT[rel])))[1]}


# The naming correction must neither raise the measured limit nor exempt new owners.
for name in ('host_gc_expiry_pass', 'host_gc_expiry_pass.part.0',
             'host_gc_expiry_pass.part.12'):
    assert not over('src/server/raft_host.c', {name: 22528})
    assert over('src/server/raft_host.c', {name: 22529}) == {name: 22529}
assert not over('src/server/raft_host.c', {'host_pub_unit_commit.constprop': 13312})
assert over('src/server/raft_host.c', {'host_pub_unit_commit.constprop.0': 13313})
assert over('src/server/raft_host.c', {'unknown.part.0': 8193})
assert over('src/server/raft_host.c', {'unknown.constprop': 8193})
assert over('src/server/raft_host.c', {'host_gc_expiry_pass_other': 8193})


def mutants():
    t = (root / 'src/meta/txn.c').read_text()
    heap = 'struct res_acc *a = malloc(sizeof(*a));'
    assert heap in t
    yield 'src/meta/txn.c', t.replace(heap, 'struct res_acc a_stack, *a = &a_stack;').replace(
        '    free(a);\n    return rc;\n}\n\nstruct pend_acc', '    return rc;\n}\n\nstruct pend_acc')
    h = (root / 'src/server/raft_host.c').read_text()
    cap = '#define HOST_CMD_COHORT_CMD_MAX 2560u'
    assert cap in h and '_Static_assert(sizeof(struct host_command_cohort)' in h
    h = h.replace(cap, '#define HOST_CMD_COHORT_CMD_MAX EFS_TXN_PREPARE_MAX')
    a = h.index('_Static_assert(sizeof(struct host_command_cohort)')
    h = h[:a] + h[h.index(');', a) + 2:]
    # the ordinary-command assertions are fine at the larger size; only the stack frames must refuse it
    yield 'src/server/raft_host.c', h


with tempfile.TemporaryDirectory(prefix='efs-txn-frames-') as d, ThreadPoolExecutor(8) as ex:
    good = {rel: ex.submit(frames, rel, (root / rel).read_text(), d + '/g%d' % i) for i, rel in enumerate(DEFAULT)}
    bad = [(rel, ex.submit(frames, rel, text, d + '/m%d' % i)) for i, (rel, text) in enumerate(mutants())]
    if '--print' in sys.argv:
        for rel, f in good.items():
            for fn, n in sorted(f.result().items(), key=lambda x: -x[1]):
                if n > 4096: print(rel, fn, n)
        sys.exit(0)
    for rel, f in good.items():
        o = over(rel, f.result())
        assert not o, ('frame over its limit', rel, o)
    for rel, f in bad:
        o = over(rel, f.result())
        assert o, ('mutant not refused', rel)
print('stack frames: %d sources within their per-function limits; on-stack res_acc and full-size cohort mutants refused PASS' % len(DEFAULT))
