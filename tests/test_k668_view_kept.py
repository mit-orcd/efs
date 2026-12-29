#!/usr/bin/env python3
"""K668: the product's decision to read() from a kept view (src/client/read.c read_view_kept), cut out of the source.

Every condition alone turns the answer off, so a build without it fails here. K668_DROP=NAME compiles the function
with that condition removed, to see its red (owned_refused, owned_mirror, owned_blocked: a part of use->owned)."""
import os, re, subprocess, sys, tempfile
from pathlib import Path

SRC_H = Path(__file__).resolve().parent.parent / 'src/client'
SRC = (SRC_H / 'read.c').read_text()
CLAUSES = {'size': 'size && right', 'right': 'right && ', 'ino': 'k->ino == ino && ', 'range': 'off + size <= k->size && ',
           'open': 'k->opened == opened && ', 'unsaved': '!unsaved &&', 'epoch': 'newest <= k->epoch && ',
           'held': ' && held',
           'age': ' &&\n           k->sent_ms && now - k->sent_ms < EFS_READ_KEPT_ATTR_MS'}

known = re.search(r'static struct read_known \{.*?\} read_known\[READ_KNOWN_SLOTS\];', SRC, re.S).group(0)
kept = re.search(r'static int read_view_kept\(.*?\n}\n', SRC, re.S).group(0)
limit = re.search(r'#define EFS_READ_KEPT_ATTR_MS (\d+)', (SRC_H.parent.parent / 'include/efs/common.h').read_text())[1]
if os.environ.get('K668_DROP') in CLAUSES:
    clause = CLAUSES[os.environ['K668_DROP']]
    assert kept.count(clause) == 1, clause
    kept = kept.replace(clause, 'right' if clause == CLAUSES['size'] else '')

PROGRAM = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#define READ_KNOWN_SLOTS 4
typedef uint64_t efs_ino_t;
#define EFS_READ_KEPT_ATTR_MS ''' + limit + '\n' + known + '\n' + kept + r'''
int main(void)
{
    struct read_known k = {.ino = 7, .opened = 100, .epoch = 3, .size = 4096, .sent_ms = 5000};
    int bad = 0;
#define IS(want, name, ...) if (read_view_kept(__VA_ARGS__) != (want)) { printf("FAIL: %s\n", name); bad = 1; }
    IS(1, "all hold", &k, 7, 0, 4096, 1, 100, 0, 3, 1, 5000)
    IS(1, "just inside the age", &k, 7, 0, 4096, 1, 100, 0, 3, 1, 5000 + EFS_READ_KEPT_ATTR_MS - 1)
    IS(0, "too old", &k, 7, 0, 4096, 1, 100, 0, 3, 1, 5000 + EFS_READ_KEPT_ATTR_MS)
    struct read_known untimed = k;
    untimed.sent_ms = 0;
    IS(0, "no send time", &untimed, 7, 0, 4096, 1, 100, 0, 3, 1, 100)
    IS(0, "size", &k, 7, 0, 0, 1, 100, 0, 3, 1, 5000)
    IS(0, "right", &k, 7, 0, 4096, 0, 100, 0, 3, 1, 5000)
    IS(0, "ino", &k, 8, 0, 4096, 1, 100, 0, 3, 1, 5000)
    IS(0, "range", &k, 7, 1, 4096, 1, 100, 0, 3, 1, 5000)
    IS(0, "open", &k, 7, 0, 4096, 1, 101, 0, 3, 1, 5000)
    IS(0, "unsaved", &k, 7, 0, 4096, 1, 100, 1, 3, 1, 5000)
    IS(0, "epoch", &k, 7, 0, 4096, 1, 100, 0, 4, 1, 5000)
    IS(0, "held", &k, 7, 0, 4096, 1, 100, 0, 3, 0, 5000)
    if (!bad)
        puts("PASS: K668 kept view: each condition alone turns it off");
    return bad;
}
'''

# read_held(): a row this mount has committed keeps its old mapping until the next pull (pull_first), so it is not held.
tag = re.search(r'struct efs_map_tag \{.*?\};', (SRC_H / 'client_internal.h').read_text(), re.S).group(0)
held = re.search(r'static int read_held\(.*?\n}\n', SRC, re.S).group(0)
if os.environ.get('K668_DROP') == 'pull_first':
    assert held.count(' && !ce.pull_first') == 1
    held = held.replace(' && !ce.pull_first', '')
PROGRAM = PROGRAM.replace('int main(void)\n{', '''
#include <pthread.h>
''' + tag + r'''
#define READ_TAG_SLOTS 4
static struct efs_map_tag read_tags[READ_TAG_SLOTS];
static pthread_mutex_t read_known_mu = PTHREAD_MUTEX_INITIALIZER;
struct efs_chunk_entry { uint64_t map_snap; uint8_t pull_first; };
static struct { pthread_mutex_t idx_mu; int export; } g_client = {PTHREAD_MUTEX_INITIALIZER, 0};
static struct efs_chunk_entry row = {.map_snap = 5};
static int efs_export_get_chunk(int *e, efs_ino_t i, uint32_t ci, struct efs_chunk_entry *ce)
{ (void)e; (void)i; (void)ci; *ce = row; return 0; }
''' + held + r'''
int main(void)
{''').replace('    if (!bad)\n', r'''    struct read_known h = {.ino = 7, .opened = 100, .generation = 1, .epoch = 3, .revision = 9};
    read_tags[5 % READ_TAG_SLOTS] = (struct efs_map_tag){.ino = 7, .snap = 5, .opened = 100, .generation = 1,
                                                         .epoch = 3, .revision = 9, .size = 4096};
    if (!read_held(7, 0, 1, 4096, &h)) { puts("FAIL: a held mapping"); bad = 1; }
    row.pull_first = 1;
    if (read_held(7, 0, 1, 4096, &h)) { puts("FAIL: pull_first"); bad = 1; }
    if (!bad)
''')

# What efs_delegation_enter() says of a read it admits: use->owned, the "right" above. Cut out of delegation.c.
deleg = (SRC_H / 'efs_fuse/delegation.c').read_text()
admit = re.search(r'        use->shared = !cached.*?use->owned = .*?;\n', deleg, re.S).group(0)
PARTS = {'owned_refused': ' && !f->refused', 'owned_mirror': ' && !f->mirror_due', 'owned_blocked': ' && !f->blocked'}
if os.environ.get('K668_DROP') in PARTS:
    part = PARTS[os.environ['K668_DROP']]
    assert admit.count(part) == 1, part
    admit = admit.replace(part, '')

ADMIT = r'''
#include <stdio.h>
struct file { int exclusive, blocked, refused, mirror_due; };
struct use { int shared, owned; };
static int owned(int cached, struct file state)
{
    struct file *f = &state;
    struct use u = {0, 0}, *use = &u;
''' + admit + r'''    return use->owned;
}
int main(void)
{
    int bad = 0;
#define IS(want, name, cached, ...) if (owned(cached, (struct file){__VA_ARGS__}) != (want)) { printf("FAIL: %s\n", name); bad = 1; }
    IS(1, "the right", 0, .exclusive = 1)
    IS(0, "shared", 0, .exclusive = 0)
    IS(0, "blocked", 0, .exclusive = 1, .blocked = 1)
    IS(0, "refused", 0, .exclusive = 1, .refused = 1)
    IS(0, "a reader let in beside a refused flush", 1, .exclusive = 1, .blocked = 1, .refused = 1)
    IS(0, "mirror_due", 0, .exclusive = 1, .mirror_due = 1)
    if (!bad)
        puts("PASS: K668 admission: the right is owned only when exclusive, not blocked, not refused and mirrored");
    return bad;
}
'''

rc = 0
with tempfile.TemporaryDirectory() as d:
    for name, program in (('view', PROGRAM), ('admit', ADMIT)):
        c = Path(d, name + '.c')
        c.write_text(program)
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wno-unused-variable', '-o', f'{d}/{name}', str(c)], check=True)
        rc |= subprocess.run([f'{d}/{name}']).returncode
sys.exit(rc)
