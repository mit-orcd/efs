#!/usr/bin/env python3
"""No stack frame in the transaction and namespace sources may outgrow its measured size.

efsd threads have a 1 MB stack (EFSD_THREAD_STACK). Raising EFS_TXN_VALUE_MAX
to 4095 made EFS_TXN_PREPARE_MAX 9,120 and EFS_TXN_RECORD_MAX ~4,700, which
silently grew two stack locals: `struct res_acc` in efs_txn_resolve (243 KB,
now heap) and `struct host_command_cohort` (eight inline PREPAREs, ~73 KB each,
two of them live in a MKDIR; now 2,560 bytes per slot). Each source is compiled
with the Makefile's own compiler and CFLAGS plus -fstack-usage, and every
function's frame is compared with a limit: the frame measured on devel plus a
margin (FRAMES holds the measured values, limit() the margin and why). A function not in the
table gets the file's default. A new 73 KB local in MKDIR or host_txn_commit_ex
therefore fails. Mutants: the accumulator back on the stack, and full-size
cohort slots, must each be refused.

Requires gcc 11 on x86-64 (-fstack-usage; the table is measured there). clang has no
per-function stack report and ignores -Werror=frame-larger-than, and another gcc
major allocates frames differently, so under any other compiler this prints
NOTRUN with that reason and exits 0.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
# source -> (default limit for a function not in FRAMES, {function: (measured, limit)})
DEFAULT = {'src/meta/txn.c': 8192, 'src/server/raft_host.c': 8192, 'src/server/handler.c': 8192,
           'src/client/inode_rpc.c': 8192, 'src/kv/kv_snap.c': 8192, 'src/mgmt/efs_mgmt.c': 8192}
GCC_MAJOR = 11  # the compiler FRAMES was measured with; any other major is NOTRUN, not a guess
# {source: {function (clone suffixes .constprop/.part/.isra/.cold dropped, clones take the max): measured bytes}}
FRAMES = {  # gcc 11, x86-64, project CFLAGS
    'src/meta/txn.c': {
        'efs_txn_prepare_excl_batch': 15424,
        'efs_txn_drop': 11616,
        'res_cb': 10864,
        'efs_txn_prepare_excl': 9952,
    },
    'src/server/raft_host.c': {
        'server_raft_host_rename_at': 122496,
        'host_query_thread': 103920,
        'server_raft_host_rmdir': 80752,
        'server_raft_host_readdir': 72368,
        'host_send': 65696,
        'drain_inbox': 62720,
        'host_pending_reads': 29936,
        'server_raft_host_report': 25176,
        'host_txn_commit_ex': 24912,
        'host_pub_unit_abort': 24800,
        'host_resize_resolve_at': 24304,
        'server_raft_host_mkdir': 23664,
        'host_txn_recover_pass': 23552,
        'host_unlink_txn': 22928,
        'host_append_close_batched': 22464,
        'host_append_prune_batched': 22416,
        'host_resolve_caught_up': 21808,
        'host_hashed_create_txn': 21760,
        'host_expiry_update_txn': 21360,
        'host_gc_expiry_pass': 21008,
        'host_gc_close_retire_batch': 20960,
        'server_raft_host_link': 20320,
        'host_dir_migrate_txn': 19696,
        'server_raft_host_submit': 19024,
        'apply_pack_cmd': 18544,
        'host_prep_value': 17456,
        'server_raft_host_getchunks': 14704,
        'server_raft_host_start': 12976,
        'server_raft_host_lane_bootstrap': 12752,
        'host_ug_pin': 12128,
        'host_pub_unit_commit': 11808,
        'host_append_prepare_ref': 10320,
        'host_append_reserve_prepare': 10320,
        'host_mtime_prepare': 10320,
        'host_append_batch_prepare': 10304,
        'host_create_ex': 9648,
        'host_prep': 9264,
        'host_prep_raw': 9248,
        'host_prep_async': 9216,
        'host_snap_export_pass': 8496,
        'host_snap_import_pass': 8368,
    },
    'src/server/handler.c': {
        'server_handle_conn': 100368,
    },
    'src/client/inode_rpc.c': {
        'efs_client_rpc_xattr': 20992,
    },
    'src/mgmt/efs_mgmt.c': {
        'cmd_status': 72256,
        'cmd_settings': 16608,
        'cmd_raft_create': 8992,
    },
}
made = subprocess.run(['make', '-s', '-f', 'Makefile', '-f', '-', 'print-flags'], cwd=root, input=
                      'print-flags:\n\t@:\n$(info $(CC))\n$(info $(CFLAGS) $(INCLUDES))\n', capture_output=True, text=True)
assert made.returncode == 0, made.stderr
cc_line, flag_line = made.stdout.strip().split('\n', 1)
cc = shlex.split(os.environ.get('CC') or cc_line)
flags = shlex.split(flag_line)
ver = subprocess.run(cc + ['--version'], capture_output=True, text=True).stdout
major = subprocess.run(cc + ['-dumpversion'], capture_output=True, text=True).stdout.strip().split('.')[0]
machine = subprocess.run(cc + ['-dumpmachine'], capture_output=True, text=True).stdout.strip()
if 'clang' in ver or 'gcc' not in ver.lower() and 'Free Software Foundation' not in ver or major != str(GCC_MAJOR):
    print('stack frames: NOTRUN (needs gcc %d -fstack-usage, the compiler FRAMES was measured with; compiler is %s)'
          % (GCC_MAJOR, ver.split('\n')[0]))
    sys.exit(0)
if not machine.startswith('x86_64'):
    print('stack frames: NOTRUN (FRAMES was measured on x86-64; target is %s)' % machine)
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
        fn = re.sub(r'(\.(constprop|part|isra|cold)(\.\d+)?)+$', '', name.split(':')[-1])
        out[fn] = max(int(n), out.get(fn, 0))
    return out


def limit(measured):
    """Measured plus 3 KB, up to a whole KB. The margin covers what moves a frame without a new
    local (register allocation and spill slots differ between hosts and gcc patch levels); the
    failures this test exists for are tens of KB (a 73 KB or 243 KB local), and a 24 KB local in
    even the largest frame still fails."""
    return -(-(measured + 3072) // 1024) * 1024


def over(rel, fr):
    table = FRAMES.get(rel, {})
    return {f: n for f, n in fr.items() if n > (limit(table[f]) if f in table else DEFAULT[rel])}


def mutants():
    t = (root / 'src/meta/txn.c').read_text()
    heap = 'struct res_acc *a = calloc(1, sizeof(*a));'
    assert heap in t
    yield 'src/meta/txn.c', t.replace(heap, 'struct res_acc a_stack, *a = &a_stack; memset(a, 0, sizeof(*a));').replace(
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
