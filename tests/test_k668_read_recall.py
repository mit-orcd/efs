#!/usr/bin/env python3
"""K668: a read() admitted under the exclusive right (answered from the kept view) is held while another mount's
write() recalls the right. The right must not be given back until that read has left, so the other mount's write()
cannot return before this read() is answered; a read() admitted afterwards is in shared mode and never uses the view.

A unit, not a mount: efs_delegation_enter/leave, the recall's reconcile/answer/quiesce are the production bodies on
real threads (tests/delegation_refused_read.py), and the hold is exact where a mount would need a timing hook between
the decision and the fetch. K668_WRONG=uncounted drops the count efs_delegation_enter() takes for an admitted read (admitted++): the drain's
flush and the SURRENDER then run beside the held read and the case aborts.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from delegation_refused_read import refused_read_source
from sanitize_env import cflags, timeout, wrap

ROOT = Path(__file__).resolve().parent.parent
MAIN = r'''
static int held, release_read;
static void *held_reader(void *unused)
{
    (void)unused;
    struct efs_file_handle h = {&file};
    struct fuse_file_info fi = {&h};
    struct efs_delegation_use use = {.reading = 1};
    assert(efs_delegation_enter(&fi, &use) == EFS_OK && use.owned && !use.shared);
    __atomic_store_n(&reading, 1, __ATOMIC_SEQ_CST);
    __atomic_store_n(&held, 1, __ATOMIC_SEQ_CST);
    while (!__atomic_load_n(&release_read, __ATOMIC_SEQ_CST))
        usleep(1000);
    assert(!__atomic_load_n(&surrendered, __ATOMIC_SEQ_CST) && "rights given back beside a held read");
    __atomic_store_n(&reading, 0, __ATOMIC_SEQ_CST);
    efs_delegation_leave(&use);
    return NULL;
}
static void *recall(void *unused)
{
    (void)unused;
    assert(reconcile(&file, 0, 0) == EFS_OK);
    return NULL;
}
int main(void)
{
    file = (struct efs_file_delegation){.ino=4097, .gen=3, .grant=81, .handles=1, .references=1, .exclusive=1};
    assert(!pthread_mutex_init(&file.transition, NULL));
    efs_cv_init(&file.changed);
    flushes = REFUSALS; /* the drain's flush succeeds */
    pthread_t r, c;
    assert(!pthread_create(&r, NULL, held_reader, NULL));
    while (!__atomic_load_n(&held, __ATOMIC_SEQ_CST))
        usleep(1000);
    assert(!pthread_create(&c, NULL, recall, NULL));
    usleep(300000);
    assert(!__atomic_load_n(&surrendered, __ATOMIC_SEQ_CST) && flushes == REFUSALS && "the recall ran past a held read");
    __atomic_store_n(&release_read, 1, __ATOMIC_SEQ_CST);
    assert(!pthread_join(r, NULL) && !pthread_join(c, NULL));
    assert(surrendered && !file.admitted);
    struct efs_file_handle h = {&file};
    struct fuse_file_info fi = {&h};
    struct efs_delegation_use use = {.reading = 1};
    assert(efs_delegation_enter(&fi, &use) == EFS_OK && use.shared && !use.owned);
    efs_delegation_leave(&use);
    puts("PASS: K668 held read: the recall waits for it, and the next read() does not use the kept view");
    return 0;
}
'''

wrong = os.environ.get('K668_WRONG') == 'uncounted'
source = refused_read_source(ROOT)
if wrong:
    for old, new in (('            f->admitted++;\n        }\n        use->file = f;', '        }\n        use->file = f;'),
                     ('    f->admitted--;\n', '    if (f->admitted)\n        f->admitted--;\n')):
        assert source.count(old) == 1, old
        source = source.replace(old, new)
source = source[:source.index('static void *reader(void *unused)')] + MAIN
with tempfile.TemporaryDirectory() as d:
    c = Path(d, 't.c')
    c.write_text(source)
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wextra', '-Werror', '-Wno-unused-variable', '-Wno-unused-function', *cflags(),
                    f'-I{ROOT}/include', f'-I{ROOT}/src/client', str(c), str(ROOT / 'src/client/progress.c'),
                    '-o', f'{d}/t'], check=True)
    sys.exit(1 if subprocess.run(wrap() + [f'{d}/t'], timeout=timeout(20)).returncode else 0)
