#!/usr/bin/env python3
"""No function in src/meta/txn.c may use more than 32 KB of stack.

efs_txn_resolve runs on the efsd apply thread (1 MB stack, EFSD_THREAD_STACK).
Raising EFS_TXN_VALUE_MAX to 4095 grew its res_acc accumulator to ~243 KB of
frame and the identified-resolve tests died with SIGSEGV; the accumulator now
lives on the heap. Mutant: put it back on the stack, the build must be refused.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
src = (root / 'src/meta/txn.c').read_text()
cc = shlex.split(os.environ.get('CC', 'cc'))
LIMIT = 32768


def compile_(text, d):
    p = Path(d) / 't.c'
    p.write_text(text)
    return subprocess.run(cc + ['-O2', '-std=gnu11', '-Werror', '-Wframe-larger-than=%d' % LIMIT,
                                '-I' + str(root / 'include'), '-I' + str(root / 'src/meta'),
                                '-c', str(p), '-o', str(Path(d) / 't.o')],
                          capture_output=True, text=True)


heap = 'struct res_acc *a = calloc(1, sizeof(*a));'
with tempfile.TemporaryDirectory(prefix='efs-txn-frames-') as d:
    r = compile_(src, d)
    assert r.returncode == 0, r.stderr
    assert heap in src
    mutant = src.replace(heap, 'struct res_acc a_stack, *a = &a_stack; memset(a, 0, sizeof(*a));').replace('    free(a);\n    return rc;\n}\n\nstruct pend_acc', '    return rc;\n}\n\nstruct pend_acc')
    assert mutant != src
    r = compile_(mutant, d)
    assert r.returncode != 0 and 'larger than' in r.stderr, r.stderr
print('txn.c stack frames: every function under %d bytes; the on-stack res_acc mutant is refused PASS' % LIMIT)
