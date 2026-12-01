#!/usr/bin/env python3
"""K211 piece 2 unit: a writer's turn, the park behind it, and where a reservation is sent first.

Runs the real turn table, host_park_us, host_append_site_of, host_append_redirect_to and host_append_park of raft_host.c.
Park: only a session reserve or probe parks, only while a turn stands on its file, never for a request that states at most
1,000 ms (0 = never: a forwarded request, an unstamped one), never behind a turn that began after it came, at most the 2 s
apply wait however large remaining_ms is (it only shortens a park: a no-progress budget is no write deadline), never when
64 turns or 256 parks stand (the request is admitted, never refused), and a session with its own OPEN rows is admitted.
Route: the leader of both groups, else the lowest member voting in both; no redirect from there, for a daemon connection
(forwarded), after a followed hint, for an abandon, or when that member is believed down. The source mutants must each fail.
Usage: test_k211_turn.py (about 4 seconds)."""
import concurrent.futures
import os, re, shlex, subprocess, sys, tempfile
from pathlib import Path
import csrc

if sys.platform != 'linux':  # pthread_condattr_setclock, which the monotonic park wait uses, is Linux's
    print('NOTRUN: needs Linux (pthread_condattr_setclock)')
    sys.exit(0)
root = Path(__file__).resolve().parents[1]
source = csrc.module('raft_host')


def cut(name):
    m = re.search(r'^static [^\n;(]*\b' + name + r'\(', source, re.M)
    assert m, name
    return source[m.start():source.index('\n}\n', m.end()) + 3]


state = source[source.index('#define HOST_TURNS'):source.index('static void host_turns_init')]
code = r'''
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define HOST_APPLY_WAIT_CAP_US 2000000ull
struct efs_raft_host { struct efs_kv *kv; };
struct efs_append_hint { uint32_t remaining_ms, flags; int server; };
static __thread struct efs_append_hint efs_tls_append;
static int holders_n; static uint8_t holder_uuid[16]; static uint8_t holders_more; static int holders_rc;
int efs_meta_apply_append_holders(struct efs_kv *kv, efs_ino_t ino, struct efs_append_holder *out, uint32_t *n, uint8_t *more, uint32_t *nopen)
{ (void)kv; (void)ino; *more = holders_more; *nopen = (uint32_t)holders_n; *n = (uint32_t)holders_n; if (holders_n) { memset(out, 0, sizeof(*out)); memcpy(out[0].uuid, holder_uuid, 16); } return holders_rc; }
''' + state + r'''
''' + cut('host_turns_init') + cut('host_turn_take') + cut('host_turn_release') + cut('host_park_us') + cut('host_turn_park') + cut('host_append_site_of') + cut('host_append_redirect_to') + cut('host_session_holds_open') + cut('host_append_park') + r'''
static double now_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
struct pk { efs_ino_t ino; uint64_t us; int r; double took; };
static void *parker(void *a) { struct pk *p = a; double t0 = now_ms(); p->r = host_turn_park(p->ino, p->us); p->took = now_ms() - t0; return NULL; }
struct rel { uint64_t tag, tag2; efs_ino_t ino2; unsigned ms; };
static void *releaser(void *a) { struct rel *r = a; usleep(r->ms * 1000); if (r->ino2) { uint64_t b = host_turn_take(r->ino2); (void)b; } host_turn_release(r->tag); return NULL; }
int main(void)
{
    struct efs_raft_host h = {0};
    uint8_t me[16] = {1}, other[16] = {2};
    /* the park bound */
    assert(host_park_us(0) == 0 && host_park_us(1000) == 0 && host_park_us(1001) == 1000 && host_park_us(1500) == 500000);
    assert(host_park_us(3000) == 2000000 && host_park_us(3001) == 2000000 && host_park_us(600000) == 2000000 && host_park_us(UINT32_MAX) == 2000000);
    /* remaining_ms is a no-progress budget, not a write deadline: a value of any size parks no longer than the cap, and at most 1,000 ms of it is kept back */
    assert(host_park_us(30000) == 2000000 && host_park_us(2000) == 1000000);
    /* no turn, no park; another file's turn, no park */
    assert(host_turn_park(7, 100000) == 0);
    uint64_t t7 = host_turn_take(7);
    assert(t7 && host_turn_park(8, 100000) == 0 && host_turn_park(7, 0) == 0);
    /* a turn nobody releases: the park ends at its bound, not before */
    double t0 = now_ms(); assert(host_turn_park(7, 60000) == 1); double took = now_ms() - t0;
    assert(took >= 55 && took < 400);
    /* the release wakes it at once */
    struct pk p = {7, 2000000, -1, 0}; pthread_t a, b; struct rel r = {t7, 0, 0, 40};
    pthread_create(&a, NULL, parker, &p); pthread_create(&b, NULL, releaser, &r); pthread_join(a, NULL); pthread_join(b, NULL);
    assert(p.r == 1 && p.took >= 30 && p.took < 400);
    /* a turn that begins after the request came does not hold it: A stands, B takes its place, the request goes on */
    uint64_t ta = host_turn_take(7); struct pk q = {7, 2000000, -1, 0}; struct rel r2 = {ta, 0, 7, 40};
    pthread_create(&a, NULL, parker, &q); usleep(10000); pthread_create(&b, NULL, releaser, &r2); pthread_join(a, NULL); pthread_join(b, NULL);
    assert(q.r == 1 && q.took < 400);
    assert(host_turn_park(7, 30000) == 1); /* B still stands for a later arrival */
    /* a full table gives no turn; a full park room admits */
    uint64_t tags[HOST_TURNS]; unsigned got = 0;
    for (unsigned i = 0; i < HOST_TURNS + 2; i++) { uint64_t t = host_turn_take(100 + i); if (t) tags[got++] = t; }
    assert(got + 1 <= HOST_TURNS + 1 && host_turn_take(999) == 0);
    for (unsigned i = 0; i < got; i++) host_turn_release(tags[i]);
    host_turn_release(host_turn_take(7)); /* free list works again */
    uint64_t tp = host_turn_take(9);
    host_turns.parked = HOST_PARKS; t0 = now_ms(); assert(host_turn_park(9, 2000000) == 0 && now_ms() - t0 < 100); host_turns.parked = 0;
    host_turn_release(tp);
    /* host_append_park: reserve and probe park, abandon, daemon connection, no stated time, an owner of OPEN rows do not */
    (void)host_turn_mine;
    struct { uint64_t len; struct efs_append_hint a; int hold; int parks; } c[] = {
        {64, {3000, 0, 0}, 0, 1}, {64 | EFS_APPEND_PROBE, {3000, 0, 0}, 0, 1}, {64, {3000, EFS_APPEND_F_HINTED, 0}, 0, 1},
        {64 | EFS_APPEND_ABANDON, {3000, 0, 0}, 0, 0}, {64, {3000, 0, 1}, 0, 0}, {64, {0, 0, 0}, 0, 0}, {64, {1000, 0, 0}, 0, 0},
        {64, {3000, 0, 0}, 1, 0}, };
    /* time it: with a turn standing a reserve waits for its release, the others return at once */
    for (unsigned i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        tp = host_turn_take(9); holders_n = c[i].hold; efs_tls_append = c[i].a; memcpy(holder_uuid, me, 16);
        struct rel rr = {tp, 0, 0, 80}; pthread_create(&b, NULL, releaser, &rr);
        t0 = now_ms(); host_append_park(&h, 9, c[i].len, me); took = now_ms() - t0;
        pthread_join(b, NULL);
        assert(c[i].parks ? took >= 60 : took < 40);
    }
    /* another session's rows do not exempt; an unreadable list or more holders than listed do */
    holders_n = 1; memcpy(holder_uuid, other, 16); efs_tls_append = (struct efs_append_hint){3000, 0, 0};
    { tp = host_turn_take(9); struct rel rr = {tp, 0, 0, 80}; pthread_create(&b, NULL, releaser, &rr); t0 = now_ms(); host_append_park(&h, 9, 64, me); took = now_ms() - t0; pthread_join(b, NULL); assert(took >= 60); }
    holders_n = 0; holders_more = 1;
    { tp = host_turn_take(9); struct rel rr = {tp, 0, 0, 80}; pthread_create(&b, NULL, releaser, &rr); t0 = now_ms(); host_append_park(&h, 9, 64, me); took = now_ms() - t0; pthread_join(b, NULL); assert(took < 40); }
    holders_more = 0; holders_rc = EFS_ERR_IO;
    { tp = host_turn_take(9); struct rel rr = {tp, 0, 0, 80}; pthread_create(&b, NULL, releaser, &rr); t0 = now_ms(); host_append_park(&h, 9, 64, me); took = now_ms() - t0; pthread_join(b, NULL); assert(took < 40); }
    holders_rc = 0;
    /* the site */
    assert(host_append_site_of(1, 2, 0x7, 1, 2, 0xe) == 2);          /* one member leads both */
    assert(host_append_site_of(1, 0, 0x7, 1, 2, 0xe) == 1);          /* split: the lowest voting in both */
    assert(host_append_site_of(0, 0, 0x7, 1, 2, 0xe) == 1);          /* a view missing */
    assert(host_append_site_of(1, 0, 0x3, 1, 2, 0xc) == -1);        /* no member votes in both */
    assert(host_append_site_of(1, -1, 0xf, 1, -1, 0xf) == 0);        /* no leaders known */
    /* the redirect */
    struct efs_append_hint plain = {5000, 0, 0}, hinted = {5000, EFS_APPEND_F_HINTED, 0}, daemon = {0, 0, 1};
    assert(host_append_redirect_to(1, 3, 0, 64, &plain) == 1 && host_append_redirect_to(1, 3, 0, 64 | EFS_APPEND_PROBE, &plain) == 1);
    assert(host_append_redirect_to(1, 1, 0, 64, &plain) == -1);                    /* this member is the site */
    assert(host_append_redirect_to(-1, 3, 0, 64, &plain) == -1);
    assert(host_append_redirect_to(1, 3, 1, 64, &plain) == -1);                    /* believed down */
    assert(host_append_redirect_to(1, 3, 0, 64, &hinted) == -1);                   /* followed a hint already */
    assert(host_append_redirect_to(1, 3, 0, 64, &daemon) == -1);                   /* forwarded */
    assert(host_append_redirect_to(1, 3, 0, 64 | EFS_APPEND_ABANDON, &plain) == -1);
    puts("K211 turn, park and route: bounds, one turn at most, full table and parks admit, exemptions, site, redirect rules PASS");
    return 0;
}
'''
MUTANTS = {
    'park-no-cap': ('return us < HOST_APPLY_WAIT_CAP_US ? us : HOST_APPLY_WAIT_CAP_US;', 'return us;'),
    'park-keeps-no-second': ('(uint64_t)(remaining_ms - 1000u) * 1000u', '(uint64_t)remaining_ms * 1000u'),
    'park-later-turns': ('host_turns.tag[i] <= limit && ', ''),
    'park-no-timeout': ('|| pthread_cond_timedwait(&host_turns.cv, &host_turns.mu, &end) == ETIMEDOUT', '|| (pthread_cond_wait(&host_turns.cv, &host_turns.mu), 0)'),
    'park-other-file': ('host_turns.ino[i] == ino;\n            if (!held', '1;\n            if (!held'),
    'park-room-ignored': ('host_turns.parked < HOST_PARKS', '1'),
    'release-no-wake': ('    pthread_cond_broadcast(&host_turns.cv);\n', ''),
    'server-parks': ('if (!us || a->server ||', 'if (!us ||'),
    'abandon-parks': ('(len & EFS_APPEND_ABANDON) || !uuid)', '!uuid)'),
    'holder-parks': ('if (pending && !host_session_holds_open(h, ino, uuid))', 'if (pending)'),
    'holder-other-session': ('if (!memcmp(hold[i].uuid, uuid, EFS_OPID_UUID_LEN))', 'if (1)'),
    'holder-error-parks': ('return 1; /* unknown: do not hold it */', 'return 0;'),
    'holder-more-parks': ('return more; /* more holders than listed: it may be one */', 'return 0;'),
    'site-lowest-first': ('if (has0 && has1 && leader0 >= 0 && leader0 == leader1)', 'if (0)'),
    'redirect-self': ('site == self || ', ''),
    'redirect-down': ('|| down ||', '||'),
    'redirect-server': ('down || a->server || ', 'down || '),
    'redirect-hinted': ('(a->flags & EFS_APPEND_F_HINTED) ||', ''),
    'redirect-abandon': ('||\n        (len & EFS_APPEND_ABANDON))', ')'),
}
cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include')]
with tempfile.TemporaryDirectory(prefix='efs-k211-turn-') as d:
    def build(name, text, limit=3):
        c = Path(d) / (name + '.c')
        c.write_text(text)
        subprocess.run(cc + ([] if name == 'real' else ['-w']) + [str(c), '-o', str(Path(d) / name)], check=True)
        return subprocess.run([str(Path(d) / name)], capture_output=True, text=True, timeout=limit)
    ok = build('real', code, 30)
    print(ok.stdout.strip() or ok.stderr.strip())
    assert ok.returncode == 0, 'K211 turn: the production functions fail their cases'
    def kill(item):
        name, (old, new) = item
        assert code.count(old) == 1, ('mutant pattern', name, code.count(old))
        try:
            return name, build(name, code.replace(old, new)).returncode != 0
        except subprocess.TimeoutExpired:
            return name, True  # a mutant that never ends is killed
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for name, killed in pool.map(kill, MUTANTS.items()):
            assert killed, 'K211 turn mutant survived: ' + name
    print('K211 turn mutants (%d) killed PASS' % len(MUTANTS))
