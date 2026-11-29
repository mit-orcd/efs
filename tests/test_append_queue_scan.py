"""Compile real queue code with slot-visit counters, without timing assertions."""
from pathlib import Path
import argparse
import os
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

repo = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, default=repo/'src/server/append_queue.c')
args = parser.parse_args()
source = args.source.read_text()
assert 'i < EFS_AQ_MAX' in source
source = source.replace('i < EFS_AQ_MAX', 'counted_lt(i, EFS_AQ_MAX)')
fixture = r'''
#include "append_queue.h"
#include <assert.h>
#include <stdio.h>
static unsigned visits;
static int counted_lt(unsigned i, unsigned max) {
    if (i < max) { visits++; return 1; }
    return 0;
}
'''+source+r'''
#define main semantic_main
'''+(repo/'tests/test_append_queue.c').read_text()+r'''
#undef main
static int reference_state(struct efs_aq *q, efs_ino_t ino, const uint8_t *uuid) {
    aq_expire(q, ino, fake);
    struct efs_aq_entry *me = aq_find(q, ino, uuid), *head = NULL;
    for (unsigned i = 0; i < EFS_AQ_MAX; i++)
        if (q->e[i].used && q->e[i].ino == ino &&
            (!head || q->e[i].arrival < head->arrival)) head = &q->e[i];
    return !head ? EFS_AQ_NONE : !me ? EFS_AQ_ABSENT :
        me == head ? EFS_AQ_HEAD : EFS_AQ_BEHIND;
}
static void equivalence(void) {
    struct efs_aq a = EFS_AQ_INIT, b = EFS_AQ_INIT;
    a.clock = tick;
    fake = 5000;
    for (unsigned round = 0; round < 100; round++) {
        memset(a.e, 0, sizeof(a.e));
        a.n = 0;
        for (unsigned i = 0; i < EFS_AQ_MAX; i++) {
            struct efs_aq_entry *e = &a.e[i];
            e->used = (i + round) % 3 != 0;
            a.n += e->used;
            e->ino = (i + round) % 7;
            e->uuid[0] = (uint8_t)i;
            e->arrival = (i * 37 + round) % EFS_AQ_MAX;
            e->last_ms = fake - EFS_AQ_LEASE_MS - 1 + (i + round) % 4;
        }
        memcpy(b.e, a.e, sizeof(a.e));
        b.n = a.n;
        uint8_t uuid[EFS_AQ_UUID] = { (uint8_t)(round * 11) };
        efs_ino_t ino = round % 9; /* includes zero and absent inodes */
        int expected = reference_state(&b, ino, uuid);
        assert(efs_aq_state(&a, ino, uuid) == expected);
        assert(a.n == b.n && !memcmp(a.e, b.e, sizeof(a.e)));
    }
    pthread_mutex_destroy(&a.mu);
    pthread_mutex_destroy(&b.mu);
}
int main(void) {
    equivalence();
    assert(semantic_main() == 0);
    struct efs_aq s = EFS_AQ_INIT;
    s.clock = tick;
    fake = 100;
    visits = 0;
    assert(efs_aq_state(&s, 99, id(0)) == EFS_AQ_NONE && visits == 0);
    assert(efs_aq_join(&s, 7, id(0)) == 0);
    visits = 0;
    assert(efs_aq_state(&s, 99, id(0)) == EFS_AQ_NONE);
    printf("unrelated inode visits=%u max=%u\n", visits, EFS_AQ_MAX);
    fflush(stdout);
    assert(visits <= EFS_AQ_MAX);
    /* Successor occupies a lower slot than the expired FIFO head. */
    assert(efs_aq_join(&s, 7, id(1)) == 0);
    efs_aq_leave(&s, 7, id(0));
    assert(efs_aq_join(&s, 7, id(2)) == 0);
    fake = 100 + EFS_AQ_LEASE_MS;
    assert(efs_aq_state(&s, 7, id(1)) == EFS_AQ_HEAD); /* strict > */
    assert(efs_aq_join(&s, 7, id(2)) == 0);
    fake++;
    assert(efs_aq_state(&s, 7, id(1)) == EFS_AQ_ABSENT);
    assert(efs_aq_state(&s, 7, id(2)) == EFS_AQ_HEAD && s.n == 1);
    fake += 2 * EFS_AQ_LEASE_MS;
    assert(efs_aq_state(&s, 99, id(2)) == EFS_AQ_NONE && s.n == 1);
    assert(efs_aq_state(&s, 7, id(2)) == EFS_AQ_NONE && s.n == 0);
    visits = 0;
    assert(efs_aq_state(&s, 7, id(2)) == EFS_AQ_NONE && visits == 0);
    pthread_mutex_destroy(&s.mu);
    puts("append queue scan: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-aq-scan-') as tmp:
    c = Path(tmp)/'scan.c'
    binary = Path(tmp)/'scan'
    c.write_text(fixture)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=c11', '-O0', '-Wall', '-Wextra',
                    '-Werror', '-I'+str(repo/'include'), '-I'+str(repo/'src/server'),
                    str(c), '-pthread', '-o', str(binary)], check=True)
    subprocess.run(wrap() + [str(binary)], check=True)
