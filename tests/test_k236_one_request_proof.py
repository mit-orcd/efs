#!/usr/bin/env python3
"""K236: the one-request proof that a LOOKUP/GETATTR row lacks no returned write of a caching mount.
The server's rule and the client's acceptance run from their production source; the mutants must each be caught."""
from pathlib import Path
import re
import subprocess
import tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
host = (root / 'src/server/raft_host.c').read_text()
deleg = (root / 'src/client/efs_fuse/delegation.c').read_text()


def fn(s, head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


code = r"""
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <sys/stat.h>
#include "efs/delegation.h"
#include "efs/common.h"
#define DELEG_BUCKETS 257u
struct efs_kv; struct efs_raft_host { struct efs_kv *kv; };
struct efs_meta_row { uint32_t mode; uint64_t generation; };
struct efs_inode { uint64_t ino, generation; };
struct efs_file_delegation { struct efs_file_delegation *next; uint64_t ino, gen; int exclusive; };
struct attr_call { int pending; };
static struct efs_meta_row row; static int row_rc, deleg_rc;
static struct efs_delegation d;
static int efs_meta_apply_get_inode(struct efs_kv *k, efs_ino_t i, struct efs_meta_row *r)
{ (void)k; (void)i; *r = row; return row_rc; }
int efs_delegation_get(struct efs_kv *k, efs_ino_t i, uint64_t g, struct efs_delegation *o)
{ (void)k; (void)i; assert(g == row.generation); *o = d; return deleg_rc; }
static int efs_client_row_uncached, resuming_attr;
static struct attr_call *attr_call;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_file_delegation *files[DELEG_BUCKETS];
""" + fn(host, 'static uint64_t host_uncached(') + fn(host, 'static int host_uncached_same(') + \
    fn(deleg, 'int efs_metadata_proved(') + r"""
int main(void)
{
    struct efs_raft_host h = {0};
    uint64_t gen = 0, was;
    row = (struct efs_meta_row){S_IFREG | 0644, 5};
    /* A file nobody ever cached is SHARED at revision 0: still a proof. */
    was = host_uncached(&h, 9, &gen);
    assert(was == 1 && gen == 5 && host_uncached_same(&h, 9, gen, was));
    for (int p = EFS_DELEG_OFFER; p <= EFS_DELEG_PAUSED; p++) {
        d.phase = p;
        assert(!host_uncached(&h, 9, &gen) && !host_uncached_same(&h, 9, 5, was));
    }
    d.phase = EFS_DELEG_SHARED;
    d.mirror_pending = 1;
    assert(!host_uncached(&h, 9, &gen) && !host_uncached_same(&h, 9, 5, was));
    d.mirror_pending = 0;
    /* A grant that came and went in between. */
    d.revision = 3;
    assert(!host_uncached_same(&h, 9, 5, was));
    d.revision = 0;
    /* A reused inode number. */
    row.generation = 6;
    assert(!host_uncached_same(&h, 9, 5, was));
    row.generation = 5;
    assert(!host_uncached_same(&h, 9, 5, 0));
    row.mode = S_IFDIR | 0755;
    assert(!host_uncached(&h, 9, &gen));
    row.mode = S_IFREG | 0644;
    row_rc = EFS_ERR_NOT_FOUND;
    assert(!host_uncached(&h, 9, &gen));
    row_rc = 0;
    deleg_rc = EFS_ERR_IO;
    assert(!host_uncached(&h, 9, &gen));

    struct efs_inode i = {9, 5};
    struct efs_file_delegation other = {0, 9, 4, 1}, f = {&other, 9, 5, 0};
    struct attr_call call = {0};
    files[9] = &f;
    assert(!efs_metadata_proved(&i));          /* no flag in the reply */
    efs_client_row_uncached = 1;
    assert(efs_metadata_proved(&i));           /* only another generation is exclusive */
    f.exclusive = 1;
    assert(!efs_metadata_proved(&i));          /* this mount caches writes itself */
    f.exclusive = 0;
    attr_call = &call;
    assert(efs_metadata_proved(&i));
    call.pending = 1;
    assert(!efs_metadata_proved(&i));          /* a parked call must finish its barrier */
    call.pending = 0;
    resuming_attr = 1;
    assert(!efs_metadata_proved(&i));
    return 0;
}
"""


def run(src):
    with tempfile.TemporaryDirectory(prefix='efs-k236-proof-') as t:
        c = Path(t) / 't.c'
        c.write_text(src)
        b = subprocess.run(['cc', *cflags(), '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-I', str(root / 'include'), str(c), '-o', t + '/t'], capture_output=True, text=True)
        assert b.returncode == 0, b.stderr
        return subprocess.run([*wrap(), t + '/t'], capture_output=True, text=True, timeout=30)


r = run(code)
assert r.returncode == 0, r.stderr
mutants = (('|| d.mirror_pending', ''), ('d.phase != EFS_DELEG_SHARED ||', ''), ('== was && now_gen == gen', '!= 0 && now_gen == gen'),
           ('&& now_gen == gen', ''), ('return d.revision + 1;', 'return 1;'), ('|| resuming_attr', ''),
           ('held |= f->exclusive;', ''), ('!efs_client_row_uncached ||', ''), ('|| !S_ISREG(row.mode)', ''))
for old, new in mutants:
    assert code.count(old) == 1, old
    assert run(code.replace(old, new)).returncode != 0, 'mutant survived: ' + old

# Order in both handlers: ReadIndex of the inode's group, the observation, and only that group is kept as covered, so
# every lane group gets a ReadIndex that began after the observation. The second look comes after the row is read.
for head, reader in (('void server_raft_host_getattr(', 'host_read_inode_lanes_reuse('),
                     ('static void host_lookup_once(', 'host_read_inode_lanes_covered(h, dent.ino')):
    body = fn(host, head)
    at = [body.index('uncached = host_uncached('), body.index('covered = ', body.index('uncached = host_uncached(')),
          body.index(reader, body.index('uncached = host_uncached(')), body.index('out->uncached =')]
    assert at == sorted(at) and 'host_read_index(' in body[body.index('unfenced hint'):at[0]], head
    assert re.search(r'covered = \(uint8_t\)\(1u << (ig|cg)\);', body[at[0]:at[2]]), head
print('K236 one-request proof: server rule, client acceptance, order, %d mutants caught PASS' % len(mutants))
