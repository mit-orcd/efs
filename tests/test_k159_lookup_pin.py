#!/usr/bin/env python3
"""K159: the retried LOOKUP's held OPEN lease (lookup.c): arming by pid, the one reference per pid and every way
it ends (the pid's next OPEN answer, a second ESTALE, age, eviction, unmount), and the call-site conditions that
keep the normal LOOKUP and OPEN free of any added work.

Compiles the production table code against stubs (a controllable clock, a release counter)."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc
s = csrc.module('efs_fuse')
a = s.index('#define K159_ARM')
tab = s[a:s.index('\nvoid fill_entry_row(', a)]
lk = s[s.index('int efs_fuse_lookup_at('):]; lk = lk[:lk.index('\n}\n')]
assert 'k159_is_armed(fuse_req_ctx(t_req)->pid)' in lk, 'every LOOKUP of a regular file by an armed pid, not a credit'
assert 'lookup_pin_lookup_start' not in s and 'lookup_pin_forget' not in s, 'FORGET and the pid\'s other requests never drop a pin'
assert 'lookup_pin_open_done(req, rc);' in s, 'every OPEN answer reaches the table'
assert 'lookup_pin_drop_all();' in s
assert not re.search(r'getenv\("EFS_K159', s)
src = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <pthread.h>
#include <sys/types.h>
typedef uint64_t fuse_ino_t;
typedef void *fuse_req_t;
#define ESTALE 116
#define EFS_IO_TIMEOUT_MS 30000
struct fuse_file_info { int flags; uint64_t fh; };
static pid_t req_pid;
struct fuse_ctx { pid_t pid; };
static struct fuse_ctx *fuse_req_ctx(fuse_req_t r) { static struct fuse_ctx c; (void)r; c.pid = req_pid; return &c; }
static uint64_t clock_us;
static uint64_t fuse_now_us(void) { return clock_us; }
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
    assert(!k159_armed_n && !k159_pins_n && !k159_is_armed(10));
    done(0, -ESTALE);                                              /* N5: a pid outside the namespace is never armed */
    assert(!k159_armed_n);
    done(10, -ESTALE);
    assert(k159_armed_n == 1 && k159_is_armed(10) && !k159_is_armed(11) && !k159_is_armed(0));
    assert(k159_is_armed(10));                                     /* a LOOKUP does not spend the arming: the kernel looks up twice */
    done(10, -ESTALE); assert(k159_armed_n == 1);                  /* re-arming does not double count; no walk was taken yet: stays armed */
    /* B1: arm, LOOKUP, FORGET, LOOKUP, OPEN. FORGET has no entry point: it cannot drop a pin. */
    k159_pin_put(7, 10, &fi);
    assert(k159_pins_n == 1 && released == 0 && k159_is_armed(10));
    k159_pin_put(8, 10, &fi);                                      /* the second LOOKUP replaces the pid's reference */
    assert(k159_pins_n == 1 && released == 1 && has(7));
    done(11, 0);                                                   /* another pid's OPEN: nothing of pid 10's moves */
    assert(k159_pins_n == 1 && k159_is_armed(10) && released == 1);
    done(10, 0);                                                   /* the pid's OPEN answer ends arming and reference */
    assert(!k159_pins_n && !k159_armed_n && released == 2 && has(8) && !k159_is_armed(10));
    /* B2: a second ESTALE after a pin was taken clears the arming (the kernel retried once; the application sees it) */
    done(10, -ESTALE); k159_pin_put(9, 10, &fi); done(10, -ESTALE);
    assert(!k159_armed_n && !k159_pins_n && released == 3 && has(9) && !k159_is_armed(10));
    done(10, -13);                                                 /* nothing armed: a refused OPEN is no work */
    assert(released == 3);
    /* a refused OPEN ends them too */
    done(10, -ESTALE); k159_pin_put(20, 10, &fi); done(10, -13);
    assert(!k159_armed_n && !k159_pins_n && released == 4 && has(20));
    /* the arm table recycles when full, never overflows */
    for (int i = 0; i < K159_ARM + 3; i++) done(100 + i, -ESTALE);
    assert(k159_armed_n <= K159_ARM);
    for (int i = 0; i < K159_ARM + 3; i++) done(100 + i, 0);
    assert(k159_armed_n == 0);
    /* N4: age. An armed pid that never opens: arming and reference expire at the next touch. */
    clock_us = 1000; done(10, -ESTALE); k159_pin_put(30, 10, &fi);
    clock_us += K159_AGE_US - 1; assert(k159_is_armed(10) && k159_pins_n == 1);
    clock_us += 1; assert(!k159_is_armed(10));                     /* a LOOKUP by anyone is a touch */
    assert(!k159_pins_n && !k159_armed_n && has(30));
    clock_us += 10; done(10, -ESTALE); k159_pin_put(31, 10, &fi); clock_us += K159_AGE_US;
    done(12, 0);                                                   /* any OPEN while a reference is held is a touch */
    assert(!k159_pins_n && !k159_armed_n && has(31));
    int base = released;
    /* eviction when full releases the TRUE oldest, not slot 0 */
    for (int i = 1; i <= K159_PINS; i++) k159_pin_put(200 + i, 50 + i, &fi);
    assert(k159_pins_n == K159_PINS && released == base);
    k159_pin_put(300, 99, &fi);                                    /* full: slot 0 (201) is the oldest */
    assert(released == base + 1 && has(201) && k159_pins_n == K159_PINS);
    k159_pin_put(301, 98, &fi);                                    /* slot 0 is now the newest; the oldest is 202 */
    assert(released == base + 2 && has(202) && !has(203) && k159_pins_n == K159_PINS);
    k159_pin_put(302, 51 + 0, &fi);                                /* pid 51's reference (201) is gone: no replacement release */
    assert(released == base + 3 && has(203));
    k159_pin_put(303, 60, &fi);                                    /* full, pid 60 holds 210: ITS reference is replaced, not the oldest */
    assert(released == base + 4 && has(210) && !has(204) && k159_pins_n == K159_PINS);
    lookup_pin_drop_all();                                         /* unmount releases every one */
    assert(!k159_pins_n && !k159_armed_n && released == base + 4 + K159_PINS);
    lookup_pin_drop_all();                                         /* nothing held: no work */
    assert(released == base + 4 + K159_PINS);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k159p-') as d:
    p = Path(d) / 't.c'; p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix('')), '-lpthread'], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
print('K159 lookup pin: one reference per armed pid, ended by the pid\'s OPEN answer, a second ESTALE, age, eviction, unmount PASS')
