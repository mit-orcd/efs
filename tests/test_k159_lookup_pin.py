#!/usr/bin/env python3
"""K159: the retried LOOKUP's held OPEN lease (lookup.c): arming by pid, credits, and every way a held
reference ends (consume, FORGET, eviction when full, unmount), plus the call-site conditions that keep the
normal LOOKUP and OPEN free of any added work.

Compiles the production table code against stubs and counts internal-open references released."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc
s = csrc.module('efs_fuse')
a = s.index('#define K159_ARM')
tab = s[a:s.index('\nvoid fill_entry_row(', a)]
# call sites: nothing is added unless a pid is armed; internal open is O_RDONLY, checked as the caller; arming only by ESTALE
lk = s[s.index('int efs_fuse_lookup_at('):]; lk = lk[:lk.index('\n}\n')]
assert 'if (__atomic_load_n(&k159_armed_n, __ATOMIC_RELAXED) && S_ISREG(row.mode) && t_req &&\n        k159_take_credit(fuse_req_ctx(t_req)->pid)) {' in lk
assert 'pfi.flags = O_RDONLY;' in lk and 'for (int t = 0; t < K159_TRIES; t++)' in lk
assert 'if (orc != -ESTALE && orc != -EBUSY && orc != -EAGAIN) break;' in lk, 'only a vanished file loops; EACCES etc. end without a pin'
assert 'if (rc == -ESTALE)\n        lookup_pin_arm(fuse_req_ctx(req)->pid);\n    else if (rc == 0)\n        lookup_pin_consume(ino);' in s
assert s.count('lookup_pin_forget(') >= 2, 'both forget handlers'
assert 'lookup_pin_drop_all();' in s
assert not re.search(r'getenv\("EFS_K159', s)
src = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <pthread.h>
#include <sys/types.h>
typedef uint64_t fuse_ino_t;
struct fuse_file_info { int flags; uint64_t fh; };
static int released, release_log[64];
static int efs_fuse_release_ino(fuse_ino_t ino, struct fuse_file_info *fi) { (void)fi; release_log[released++ % 64] = (int)ino; return 0; }
''' + tab + r'''
static int has(int ino) { for (int i = 0; i < released && i < 64; i++) if (release_log[i] == ino) return 1; return 0; }
int main(void)
{
    struct fuse_file_info fi = {0};
    assert(!k159_armed_n && !k159_pins_n);                         /* normal path: both counters zero */
    assert(!k159_take_credit(10));                                 /* unarmed pid: no lease */
    lookup_pin_arm(10);
    assert(k159_armed_n == 1 && !k159_take_credit(11));            /* another pid is not armed */
    for (int i = 0; i < K159_CREDIT; i++) assert(k159_take_credit(10));
    assert(!k159_take_credit(10) && k159_armed_n == 0);            /* credit ends the arming */
    lookup_pin_arm(10); lookup_pin_arm(10);
    assert(k159_armed_n == 1);                                     /* re-arming does not double count */
    for (int i = 0; i < K159_ARM + 3; i++) lookup_pin_arm(100 + i);/* a full table recycles, never overflows */
    assert(k159_armed_n <= K159_ARM);
    k159_pin_put(7, &fi); k159_pin_put(8, &fi);
    assert(k159_pins_n == 2 && released == 0);
    lookup_pin_consume(7);                                         /* the kernel's OPEN took its own */
    assert(released == 1 && has(7) && k159_pins_n == 1);
    lookup_pin_forget(9);                                          /* another inode: untouched */
    assert(released == 1 && k159_pins_n == 1);
    lookup_pin_forget(8);                                          /* FORGET releases the lease */
    assert(released == 2 && has(8) && !k159_pins_n);
    for (int i = 1; i <= K159_PINS; i++) k159_pin_put(200 + i, &fi);
    assert(k159_pins_n == K159_PINS && released == 2);
    k159_pin_put(300, &fi);                                        /* full: the oldest is released */
    assert(k159_pins_n == K159_PINS && released == 3);
    lookup_pin_drop_all();                                         /* unmount releases every one */
    assert(!k159_pins_n && released == 3 + K159_PINS);
    lookup_pin_consume(1); lookup_pin_forget(1); lookup_pin_drop_all();   /* nothing held: no work */
    assert(released == 3 + K159_PINS);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k159p-') as d:
    p = Path(d) / 't.c'; p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix('')), '-lpthread'], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
print('K159 lookup pin: armed by an ESTALE pid only, released by consume/FORGET/eviction/unmount PASS')
