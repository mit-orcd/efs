#!/usr/bin/env python3
"""No stack frame in the transaction and namespace sources may be oversized.

efsd threads have a 1 MB stack (EFSD_THREAD_STACK). Raising EFS_TXN_VALUE_MAX
to 4095 made EFS_TXN_PREPARE_MAX 9,120 and EFS_TXN_RECORD_MAX ~4,700, which
silently grew two stack locals: `struct res_acc` in efs_txn_resolve (243 KB,
now heap) and `struct host_command_cohort` (eight inline PREPAREs, ~73 KB each,
two of them live in a MKDIR; now 2,560 bytes per slot). Each source is compiled
with the Makefile's own compiler and CFLAGS plus -Werror=frame-larger-than:
txn.c at 32 KB; the others at 128 KB, one eighth of the thread stack, so the
deepest handler -> host -> txn chain (a few such frames) stays under half of
it. Mutants: the accumulator back on the stack, and full-size cohort slots,
must each be refused.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
LIMITS = {'src/meta/txn.c': 32768, 'src/server/raft_host.c': 131072, 'src/server/handler.c': 131072,
          'src/client/inode_rpc.c': 131072, 'src/kv/kv_snap.c': 131072, 'src/mgmt/efs_mgmt.c': 131072}
made = subprocess.run(['make', '-s', '-f', 'Makefile', '-f', '-', 'print-flags'], cwd=root, input=
                      'print-flags:\n\t@:\n$(info $(CC))\n$(info $(CFLAGS) $(INCLUDES))\n', capture_output=True, text=True)
assert made.returncode == 0, made.stderr
cc_line, flag_line = made.stdout.strip().split('\n', 1)
cc = shlex.split(os.environ.get('CC') or cc_line)
flags = shlex.split(flag_line)


def compile_(rel, text, limit, d):
    os.makedirs(d)
    p = Path(d) / (Path(rel).stem + '.c')
    p.write_text(text)
    r = subprocess.run(cc + flags + ['-Werror=frame-larger-than=%d' % limit, '-I' + str(root / Path(rel).parent),
                                     '-c', str(p), '-o', str(p.with_suffix('.o'))],
                       cwd=root, capture_output=True, text=True)
    return r


def frame_refused(r):
    return r.returncode != 0 and ('larger than' in r.stderr or 'exceeds limit' in r.stderr)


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
    yield 'src/server/raft_host.c', h[:a] + h[h.index(');', a) + 2:]


with tempfile.TemporaryDirectory(prefix='efs-txn-frames-') as d, ThreadPoolExecutor(8) as ex:
    good = {rel: ex.submit(compile_, rel, (root / rel).read_text(), lim, d + '/g' + str(i)) for i, (rel, lim) in enumerate(LIMITS.items())}
    bad = []
    for i, (rel, text) in enumerate(mutants()):
        bad.append((rel, ex.submit(compile_, rel, text, LIMITS[rel], d + '/m%d' % i)))
    for rel, f in good.items():
        r = f.result()
        assert r.returncode == 0, (rel, r.stderr[-2000:])
    for rel, f in bad:
        r = f.result()
        assert frame_refused(r), ('mutant not refused', rel, r.stderr[-1500:])
print('stack frames: %d sources under their limit; on-stack res_acc and full-size cohort mutants refused PASS' % len(LIMITS))
