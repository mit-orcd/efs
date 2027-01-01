#!/usr/bin/env python3
"""K481: a flush that waits behind a full member ends in ENOSPC only for the right reason.

Sliced flush with the real put_window.c and progress.c. A scripted owner
can refuse the matching snapshot, close while its waiter wakes, or refuse
only an unrelated upload. The chunk state and the flush's own PUT are stubs.
Four cases over three members (the whole
placement of a chunk, EFS_NUM_FRAGMENTS = 3):

  A   the owner's PUT returned QUOTA before its window closed.
      Expect -11 (ENOSPC).
  B1  the window hangs and no member refused. Expect -13 (EIO). Green today.
  B2  the window hangs for another reason (member 1 silent) while member 3
      refused as full within this wait. Expect -13. Green today; a check that
      only counts members, as put_full_no_stripe() does, turns it into -11.
  C   the owner's PUT was refused as full, the window closes with its -11 and
      the waiter sees the chunk still dirty. Expect one PUT (the owner's) and
      the end. A retry by the flush would send a second PUT.

The wide mutant adds put_full_no_stripe() at the window wait. It
must fail B2, which shows the check needs the placement's silent members.
Only the matching snapshot can supply a quota verdict.
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).parent))
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
override = os.environ.get('K481_FLUSH_SOURCE')  # the flush's write.c, for a mutant copy
WRITE = Path(override) if override else root / 'src/client/write.c'


def fn(text, name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


write = WRITE.read_text()
FLUSH = fn(write, 'dcache_flush_owned_pass')
NOSTRIPE = fn(write, 'put_full_no_stripe')

# The wait's site: the first loop's return of the window wait (write.c:10432-10434).
WAIT_SITE = ('            int wr = put_win_wait_marked(ino, ci, w);\n'
             '            if (wr < 0) {\n'
             '                stage = "put-window";\n'
             '                pipe.rc = wr;\n')
assert FLUSH.count(WAIT_SITE) == 1, 'wait site moved: re-read write.c'
WIDE_SITE = ('            int wr = put_win_wait_marked(ino, ci, w);\n'
             '            if (wr < 0) {\n'
             '                stage = "put-window";\n'
             '                pipe.rc = (wr == EFS_ERR_BUSY && put_full_no_stripe(now_ms, 0)) ? EFS_ERR_QUOTA : wr;\n')

CODE = r'''
#include "efs/common.h"
#include "client/put_full.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <pthread.h>
#include <sched.h>
#define EFS_WAIT_B_MS EFS_IO_TIMEOUT_MS
struct put_win_flush { int unused; };
struct flush_pipe { int rc; };

/* ---- the scripted world ---- */
static uint64_t now_ms = 1000000;
static int nput;                  /* PUTs sent for this flush: the owner's and the flush's own */
static int window_pending;        /* a window is open for the chunk when the waiter first looks */
static int closes_while_waiting;
static int owner_refuses;         /* the owner's PUT is refused as full before the wait returns */
static int add_result;            /* the flush's own PUT outcome */
static int looked;
static struct { uint32_t node_count; struct { efs_node_id_t id; } nodes[EFS_MAX_NODES]; } g_client;
static struct put_full_member g_put_full[EFS_MAX_NODES + 1];
static int silent_member;         /* 0: none; else the id whose window holds nothing and answers nothing */
static int refused_members[EFS_MAX_NODES + 1];
static int down_members[EFS_MAX_NODES + 1];
static int efs_client_node_is_down(efs_node_id_t id) { return down_members[id]; }

static void refuse(efs_node_id_t id)
{
    struct efs_put_full a = { .wait = 1, .reclaimed = 0 };
    (void)put_full_note(&g_put_full[id], &a, now_ms, EFS_WAIT_B_MS);
    refused_members[id] = 1;
}

static void dcache_ensure(void) {}
static uint32_t *ci_list;
static int put_win_flush_keys(struct put_win_flush *r, uint32_t **out)
{
    (void)r;
    ci_list = malloc(sizeof(uint32_t));
    ci_list[0] = 0;
    *out = ci_list;
    return 1;
}
static int cmp_u32(const void *a, const void *b) { (void)a; (void)b; return 0; }
static void flush_pipe_init(struct flush_pipe *p) { p->rc = EFS_OK; }
static int flush_pipe_drain(struct flush_pipe *p) { return p->rc; }
static int flush_pipe_add(struct flush_pipe *p, efs_ino_t ino, uint32_t ci, uint8_t *copy,
                          uint32_t len, uint64_t bg, uint64_t seq, uint32_t end, uint32_t doff,
                          uint32_t dlen, void *obs)
{
    (void)ino; (void)ci; (void)copy; (void)len; (void)bg; (void)seq; (void)end; (void)doff;
    (void)dlen; (void)obs;
    nput++;
    p->rc = add_result;            /* the flush's own PUT: refused as full in C */
    if (add_result == EFS_ERR_QUOTA) { refuse(1); refuse(2); }
    return EFS_OK;
}
static uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
static int efs_client_rpc_past_deadline(void) { return 0; }
static int dcache_own_look(efs_ino_t ino, uint32_t ci, uint64_t seq0, uint64_t w_in, int claim, uint64_t *w)
{
    (void)ino; (void)ci; (void)seq0; (void)w_in; (void)claim;
    if (!looked++) {               /* the first look: the window of the owner */
        if (!window_pending)
            return 1;
        *w = 1;
        return 2;
    }
    return 1;                      /* after the wait the chunk is still dirty */
}
/* Separate translation unit so the flush's mocks stay private here. */
extern unsigned put_win_mark_waiters;
int put_win_own_scope(int);
int put_win_open(efs_ino_t, uint32_t, uint64_t);
void put_win_close(efs_ino_t, uint32_t);
int put_win_quota(efs_ino_t, uint32_t, uint64_t, int);
void put_win_marked(efs_ino_t, uint32_t, uint64_t);
int put_win_wait_marked(efs_ino_t, uint32_t, uint64_t);
void efs_buf_pressure_progress(void) {}
uint64_t efs_net_deadline_ms(void) { return closes_while_waiting ? 0 : 1; }

static void *close_owner(void *unused)
{
    while (!__atomic_load_n(&put_win_mark_waiters, __ATOMIC_ACQUIRE))
        sched_yield();
    assert(!put_win_quota(1, 0, 2, 0));
    assert(put_win_quota(1, 0, 1, 0));
    assert(put_win_quota(1, 0, 1, 1));
    put_win_close(1, 0);
    return NULL;
}

static int wait_for_owner(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    pthread_t owner;
    assert(ino == 1 && ci == 0 && seq == 1);
    assert(put_win_open(ino, ci, seq) == EFS_OK);
    if (owner_refuses) {
        nput++;
        refuse(1);
        refuse(2);
        if (closes_while_waiting)
            assert(!pthread_create(&owner, NULL, close_owner, NULL));
        else
            put_win_quota(ino, ci, seq, 1);
    } else if (silent_member) {
        put_win_quota(ino + 1, ci, seq, 1);
        put_win_quota(ino, ci + 1, seq, 1);
        put_win_quota(ino, ci, seq + 1, 1);
    }
    int rc = put_win_wait_marked(ino, ci, seq);
    if (closes_while_waiting)
        assert(!pthread_join(owner, NULL));
    else {
        if (!owner_refuses) {
            put_win_marked(ino, ci, seq);
            assert(put_win_wait_marked(ino, ci, seq) == 0);
        } else {
            assert(put_win_wait_marked(ino, ci, seq) == EFS_ERR_QUOTA);
        }
        put_win_close(ino, ci);
    }
    return rc;
}
#define put_win_wait_marked wait_for_owner
static int dcache_steal_dirty(efs_ino_t ino, uint32_t ci, uint8_t **copy, uint32_t *len, uint64_t *bg,
                              uint64_t *seq, uint32_t *end, uint32_t *doff, uint32_t *dlen, void *obs, int *have)
{
    (void)ino; (void)ci; (void)obs;
    static uint8_t one[1];
    *copy = one; *len = 1; *bg = 0; *seq = 0; *end = 1; *doff = 0; *dlen = 1; *have = 0;
    return 1;
}
static uint64_t dcache_newest_stored(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; return 0; }
static void put_win_flush_again(struct put_win_flush *r, uint32_t ci) { (void)r; (void)ci; }
static int dcache_retire_gone(efs_ino_t ino, uint32_t ci, int st) { (void)ino; (void)ci; (void)st; return 0; }
static int put_win_owning(void) { return 1; }

#define EFS_ERR_DRAIN_BUDGET (-1000)
'''

# The flush body as the real file has it; no edits.
PRODUCT_BODY = FLUSH
WIDE_BODY = FLUSH.replace(WAIT_SITE, WIDE_SITE)
assert WIDE_BODY != FLUSH

MAIN = r'''
static void setup(int member_1_silent, int member_3_refuses, int owner_refuse, int closes, int add, int window)
{
    memset(refused_members, 0, sizeof refused_members);
    memset(g_put_full, 0, sizeof g_put_full);
    g_client.node_count = 3;
    for (uint32_t i = 0; i < 3; i++) g_client.nodes[i].id = i + 1;
    nput = 0; looked = 0; add_result = add; window_pending = window;
    closes_while_waiting = closes;
    owner_refuses = owner_refuse;
    silent_member = member_1_silent ? 1 : 0;
    if (member_3_refuses) refuse(3);
}

#undef put_win_wait_marked
int main(int argc, char **argv)
{
    const char *which = argc > 1 ? argv[1] : "";
    struct put_win_flush r; memset(&r, 0, sizeof r);
    int rc = 0;
    /* A close retry can own the PUT, with no other waiter. Asking
     * whether the flush depends on it must leave success possible. */
    assert(!put_win_own_scope(1));
    assert(!put_win_open(7, 3, 9));
    assert(put_win_own_scope(0));
    assert(!put_win_quota(7, 3, 8, 0));
    assert(put_win_quota(7, 3, 9, 0));
    assert(put_win_quota(7, 3, 9, 0));
    put_win_marked(7, 3, 9);
    assert(put_win_wait_marked(7, 3, 9) == 0);
    put_win_close(7, 3);
    if (!strcmp(which, "A")) {
        /* the owner has a final quota result but has yet to close the window */
        setup(0, 0, 1, 0, EFS_OK, 1);
        refuse(1); refuse(2);                   /* the owner's refusal, before this wait's end */
        rc = dcache_flush_owned_pass(1, &r, 0);
    } else if (!strcmp(which, "B1")) {
        setup(0, 0, 0, 0, EFS_OK, 1);
        rc = dcache_flush_owned_pass(1, &r, 0);
    } else if (!strcmp(which, "B2")) {
        /* member 1 silent (its window holds nothing and answers nothing); member 3 refused within this wait */
        setup(1, 1, 0, 0, EFS_OK, 1);
        rc = dcache_flush_owned_pass(1, &r, 0);
    } else if (!strcmp(which, "C")) {
        /* owner refused as full, the window closes with its -11; the flush must not send its own PUT */
        setup(0, 0, 1, 1, EFS_ERR_QUOTA, 1);
        rc = dcache_flush_owned_pass(1, &r, 0);
    } else {
        fprintf(stderr, "usage: unit A|B1|B2|C\n");
        return 2;
    }
    printf("RESULT %s rc=%d nput=%d\n", which, rc, nput);
    return 0;
}
'''

PRELUDE = CODE + r''''''


def program(body):
    return PRELUDE + '\n' + NOSTRIPE + '\n' + body + '\n' + MAIN


def run_one(src, d, name):
    c = Path(d) / (name + '.c')
    c.write_text(src)
    exe = Path(d) / name
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                                    '-Wno-unused-variable', '-Wno-unused-parameter',
                                    '-I', str(root / 'include'), '-I', str(root / 'src'),
                                    '-I', str(root / 'src/client'), '-pthread', '-D_GNU_SOURCE',
                                    str(root / 'src/client/put_window.c'), str(root / 'src/client/progress.c'),
                                    str(c), '-o', str(exe)], check=True)
    out = {}
    for case in ['A', 'B1', 'B2', 'C']:
        r = subprocess.run(wrap() + [str(exe), case], capture_output=True, text=True, timeout=timeout(60))
        m = re.search(r'RESULT (\S+) rc=(-?\d+) nput=(\d+)', r.stdout)
        assert m, (case, r.stdout, r.stderr)
        out[case] = (int(m.group(2)), int(m.group(3)))
    return out


EXPECT = {'A': (-11, None), 'B1': (-13, 0), 'B2': (-13, None), 'C': (-11, 1)}


def check(out):
    bad = []
    for case, (want_rc, want_puts) in EXPECT.items():
        rc, nput = out[case]
        ok = rc == want_rc and (want_puts is None or nput == want_puts)
        if not ok:
            bad.append('%s: rc=%d (want %d), nput=%d%s' % (
                case, rc, want_rc, nput, '' if want_puts is None else ' (want %d)' % want_puts))
    return bad


def main():
    with tempfile.TemporaryDirectory() as d:
        product = run_one(program(PRODUCT_BODY), d, 'product')
        wide = run_one(program(WIDE_BODY), d, 'wide')
    for case in ['A', 'B1', 'B2', 'C']:
        print('product %-2s rc=%d nput=%d' % (case, *product[case]))
    for case in ['A', 'B1', 'B2', 'C']:
        print('wide    %-2s rc=%d nput=%d' % (case, *wide[case]))
    bad = check(product)
    wide_bad = [c for c in check(wide) if c.startswith('B2')]
    assert wide_bad, 'the wide check must fail B2 (false ENOSPC)'
    print('wide mutant caught by B2: ' + wide_bad[0])
    if bad:
        print('K481 unit RED on the product source:')
        for b in bad:
            print('  ' + b)
        return 1
    print('K481 unit PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
