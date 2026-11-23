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
assert 'lookup_pin_open_done(req, rc);' in s, 'every OPEN answer reaches the table'
assert 'lookup_pin_lookup_start(fuse_req_ctx(t_req)->pid);' in lk, "the pid's next LOOKUP drops a reference no OPEN followed"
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
typedef void *fuse_req_t;
static pid_t req_pid;
struct fuse_ctx { pid_t pid; };
static struct fuse_ctx *fuse_req_ctx(fuse_req_t r) { static struct fuse_ctx c; (void)r; c.pid = req_pid; return &c; }
#define ESTALE 116
static int released, release_log[64];
static int efs_fuse_release_ino(fuse_ino_t ino, struct fuse_file_info *fi) { (void)fi; release_log[released++ % 64] = (int)ino; return 0; }
''' + tab + r'''
static int has(int ino) { for (int i = 0; i < released && i < 64; i++) if (release_log[i] == ino) return 1; return 0; }
static void done(pid_t pid, int rc) { req_pid = pid; lookup_pin_open_done(NULL, rc); }
int main(void)
{
    struct fuse_file_info fi = {0};
    assert(!k159_armed_n && !k159_pins_n);                         /* normal path: both counters zero */
    done(10, 0); done(10, -13);                                    /* ordinary OPEN answers: no table work, no arming */
    assert(!k159_armed_n && !k159_pins_n && !k159_take_credit(10));
    done(10, -ESTALE);
    assert(k159_armed_n == 1 && !k159_take_credit(11));            /* another pid is not armed */
    assert(k159_take_credit(10) && !k159_take_credit(10) && k159_armed_n == 0);  /* ONE credit ends the arming */
    done(10, -ESTALE); done(10, -ESTALE);
    assert(k159_armed_n == 1);                                     /* re-arming does not double count */
    done(10, 0);                                                   /* B1: a successful OPEN ends an arming the re-walk never used */
    assert(k159_armed_n == 0 && !k159_take_credit(10));
    for (int i = 0; i < K159_ARM + 3; i++) done(100 + i, -ESTALE); /* a full table recycles, never overflows */
    assert(k159_armed_n <= K159_ARM);
    for (int i = 0; i < K159_ARM + 3; i++) done(100 + i, 0);
    assert(k159_armed_n == 0);
    k159_pin_put(7, 10, &fi); k159_pin_put(8, 11, &fi);
    assert(k159_pins_n == 2 && released == 0);
    done(10, 0);                                                   /* the pid's OPEN took its own: ITS pin goes, not pid 11's */
    assert(released == 1 && has(7) && k159_pins_n == 1);
    lookup_pin_forget(9);                                          /* another inode: untouched */
    assert(released == 1 && k159_pins_n == 1);
    lookup_pin_lookup_start(12);                                   /* another pid's LOOKUP: untouched */
    assert(released == 1 && k159_pins_n == 1);
    lookup_pin_lookup_start(11);                                   /* B2: pid 11 looked up again, no OPEN followed */
    assert(released == 2 && has(8) && !k159_pins_n);
    k159_pin_put(20, 5, &fi); done(5, -ESTALE);                    /* an OPEN failing for the pid ends its pins too */
    assert(released == 3 && has(20) && !k159_pins_n);
    k159_take_credit(5);
    k159_pin_put(9, 6, &fi);
    lookup_pin_forget(9);                                          /* FORGET releases it */
    assert(released == 4 && has(9) && !k159_pins_n);
    for (int i = 1; i <= K159_PINS; i++) k159_pin_put(200 + i, 50 + i, &fi);
    assert(k159_pins_n == K159_PINS && released == 4);
    lookup_pin_forget(205); k159_pin_put(205, 99, &fi);            /* a hole is reused: nothing evicted */
    assert(released == 5 && k159_pins_n == K159_PINS);
    lookup_pin_forget(201); k159_pin_put(201, 97, &fi);            /* slot 0 now holds the NEWEST */
    assert(released == 6 && k159_pins_n == K159_PINS);
    k159_pin_put(300, 98, &fi);                                    /* full: the OLDEST (202, slot 1) goes, not slot 0 */
    assert(released == 7 && has(202) && !has(206) && k159_pins_n == K159_PINS);
    lookup_pin_drop_all();                                         /* unmount releases every one */
    assert(!k159_pins_n && released == 7 + K159_PINS);
    lookup_pin_forget(1); lookup_pin_lookup_start(1); lookup_pin_drop_all();   /* nothing held: no work */
    assert(released == 7 + K159_PINS);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k159p-') as d:
    p = Path(d) / 't.c'; p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix('')), '-lpthread'], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
print('K159 lookup pin: armed by an ESTALE pid only, released by consume/FORGET/eviction/unmount PASS')
