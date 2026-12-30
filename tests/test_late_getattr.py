#!/usr/bin/env python3
"""A GETATTR/LOOKUP reply asked before this mount's ftruncate() and adopted after it returned. K564 checks the table and the caller.

Usage: test_late_getattr.py [source tree, default this one]     (another tree: built with this tree's harness)

REAL: src/client/read.c, ops.c (efs_client_truncate/resize_file, adopt_rpc_inode, the stat calls), src/meta/metadata.c,
src/common/common.c, as tests/test_stale_pull_order.py builds them; part 2: write.c's report_claim_sizes() and the
published-size table, as tests/test_k201_ordered_size.py slices them.
MODELLED: the server (one size/epoch/revision; SETATTR and GETCHUNKS), every RPC, the dcache and the write path (stubs:
a cache drop is only recorded), the REPORT of dirty data before a truncate (returns OK, sends nothing). The FUSE layer
and the kernel are absent. A unit's model is not a mount.

Each arm prints what the CALLER gets (stat() that asks, read()) and what the mount's TABLE holds; exit status of an
arm: bit 1 caller wrong, bit 2 table wrong. "early=1" is the control: the same reply let go before ftruncate().
"""
import sys, os, subprocess, tempfile
from pathlib import Path
root = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()
base = (Path(__file__).resolve().parent / 'test_stale_pull_order.py').read_text()
ns = {'__file__': str(root / 'tests/x.py')}
exec(base[:base.index('ARMS = [')], ns)
S = ns['STUBS']
S = S[:S.index('int main(int argc')]
def sub(a, b):
    global S
    assert S.count(a) == 1, a
    S = S.replace(a, b)
sub("} srv = {OLD_GEN, 1, 5};", "} srv = {OLD_GEN, 1, 5};\nstatic uint64_t srv_size = CS;\nstatic uint32_t srv_chunks = 1;\nstatic int pulls;")
sub("static pthread_t holder;\n", "static pthread_t holder;\nstatic __thread int hold_attr;\nstatic void attr_hold(void)\n{\n    if (!hold_attr)\n        return;\n    pthread_mutex_lock(&mu);\n    held = 1;\n    pthread_cond_broadcast(&cv);\n    while (!released)\n        pthread_cond_wait(&cv, &mu);\n    pthread_mutex_unlock(&mu);\n}\n")
sub("*n = ci == 0 ? 1 : 0;", "pulls++;\n    *n = 0;\n    for (uint32_t k = ci; k < 32 && (srv_chunks >> k & 1); k++) { r[*n] = r[0]; r[*n].chunk_index = k; (*n)++; }")
sub("    r->size = CS;\n    r->generation = 1;", "    r->size = srv_size; /* as the server held it when asked */\n    r->generation = 1;")
sub("    r->revision = srv.rev;\n    efs_client_epoch_note(ino, r->content_epoch);\n}", "    r->revision = srv.rev;\n}\nstatic void arrive(efs_ino_t ino, struct efs_inode *r) { attr_hold(); efs_client_epoch_note(ino, r->content_epoch); }")
sub("{ (void)x; fill(ino, r); return EFS_OK; }", "{ (void)x; fill(ino, r); arrive(ino, r); return EFS_OK; }")
sub("    (void)nid; (void)c;\n    fill(ino, r);", "    (void)nid; (void)c;\n    fill(ino, r); arrive(ino, r);")
S += r'''
/* The model has no outer request and SETATTR never refuses the expected state. */
uint64_t efs_request_end_ms(void) { return 0; }
int efs_client_report_dirty_ino(efs_ino_t i, int sync) { (void)i; (void)sync; return EFS_OK; }
static int drops; static uint32_t drop_ci[16];
void efs_dcache_drop_if_clean(efs_ino_t i, uint32_t c) { (void)i; drop_ci[drops++ & 15] = c; }
int efs_client_mtime_is_pinned(efs_ino_t i) { (void)i; return 0; }
int efs_client_putid_owns(efs_ino_t i, uint32_t c, uint64_t g) { (void)i; (void)c; (void)g; return 0; } /* model: no PUT of this mount owns a generation */
static uint64_t setattr_sizes[8]; static int setattrs;
int efs_client_rpc_setattr(efs_export_id_t x, efs_ino_t ino, uint32_t mask, uint32_t mode, uid_t uid, gid_t gid,
                           uint64_t size, uint64_t mtime, uint32_t nsec, uint64_t atime, uint32_t ansec,
                           const uint64_t *expect, struct efs_inode *o)
{
    (void)x; (void)mask; (void)mode; (void)uid; (void)gid; (void)atime; (void)ansec; (void)expect;
    if (size < srv_size)
        srv.epoch++;
    /* A base-size-only extension need not change a lane sequence. */
    if (size <= srv_size || !getenv("K564_BASE_ONLY"))
        srv.rev++;
    srv_size = size;
    srv_chunks &= (uint32_t)((1u << ((size + CS - 1) / CS)) - 1);
    fill(ino, o);
    o->mtime = mtime, o->mtime_nsec = nsec;
    setattr_sizes[setattrs++ & 7] = size;
    efs_client_epoch_note(ino, o->content_epoch);
    return EFS_OK;
}
static struct efs_inode late_row;
static void *late_getattr(void *a)
{
    hold_attr = 1;
    assert(efs_client_stat_refresh(INO, &late_row) == EFS_OK);
    return a;
}
static void *late_lookup(void *a) /* lookup.c:307: the reply of a LOOKUP goes to efs_client_adopt_lookup */
{
    hold_attr = 1;
    fill(INO, &late_row);
    arrive(INO, &late_row);
    efs_client_adopt_lookup(&late_row, NULL);
    return a;
}
static uint64_t table_size(void) { struct efs_inode r; assert(efs_client_stat_local(INO, &r) == EFS_OK); return r.size; }
static uint64_t table_epoch(void) { struct efs_inode r; assert(efs_client_stat_local(INO, &r) == EFS_OK); return r.content_epoch; }
static size_t last_got;
static void show_read(const char *what, uint64_t off)
{
    size_t got = 0;
    memset(out, '.', 4096);
    int rc = efs_client_read_open(INO, off, 4096, (char *)out, &got);
    char c = got ? (char)out[0] : '-';
    last_got = got;
    printf("  %s: read(4096 at %llu) rc=%d returned=%zu bytes=%s\n", what, (unsigned long long)off, rc, got,
           !got ? "none(EOF)" : c == 'O' ? "OLD" : c == 0 ? "zeros" : "?");
}
int main(int argc, char **argv)
{
    assert(argc == 6);
    int lookup = !strcmp(argv[1], "lookup");
    const char *what = argv[2];                /* stat | read | readfirst */
    uint64_t before = strtoull(argv[3], 0, 0), to = strtoull(argv[4], 0, 0);
    int early = atoi(argv[5]);                 /* control: the reply is let go before ftruncate() */
    pthread_mutex_init(&g_client.idx_mu, NULL);
    efs_export_init(&g_client.export, 1, "t");
    g_client.export.chunk_size = CS;
    g_client.export_id = g_client.export.id;
    g_client.conn_pool_size = 16;
    srv_size = before;
    srv_chunks = before ? 1 : 0;
    struct efs_inode ino;
    fill(INO, &ino);
    arrive(INO, &ino);
    assert(efs_export_upsert_inode(&g_client.export, &ino) == 0);
    if (before)
        assert(first_byte(0) == 'O');
    held = released = 0;
    pthread_t t;
    assert(!pthread_create(&t, NULL, lookup ? late_lookup : late_getattr, NULL));
    pthread_mutex_lock(&mu);
    while (!held)
        pthread_cond_wait(&cv, &mu);
    pthread_mutex_unlock(&mu);
    if (early) {
        release_old_reply_of(t);
    }
    if (!strcmp(what, "shrunk")) { /* the file grew by a second chunk after the ask; this mount has read it */
        struct efs_inode r;
        srv_size = 2 * CS, srv_chunks = 3, srv.rev++;
        assert(efs_client_stat_open(INO, &r) == EFS_OK && r.size == 2 * CS);
        show_read("chunk 1 before", CS);
        if (!early)
            release_old_reply_of(t);
        uint64_t seen_late = table_size();
        printf("  table after the reply: %llu (the file is %u)\n", (unsigned long long)seen_late, 2 * CS);
        drops = 0;
        assert(efs_client_truncate(INO, to) == EFS_OK);
        printf("  ftruncate(%llu): clean-cache drops asked for %d chunk(s):", (unsigned long long)to, drops);
        for (int k = 0; k < drops; k++) printf(" %u", drop_ci[k]);
        printf("\n");
        assert(efs_client_truncate(INO, 2 * CS) == EFS_OK);
        int p = pulls;
        show_read("chunk 1 after ftruncate up again", CS);
        printf("  GETCHUNKS asked by that read: %d\n", pulls - p);
        return (out[0] != 0) | (seen_late != 2 * CS) << 1;
    }
    int trc = efs_client_truncate(INO, to);
    uint64_t ep_after = efs_client_epoch_get(INO);
    if (!early)
        release_old_reply_of(t);
    printf("%s before=%llu ftruncate(%llu)=%d reply %s:\n", argv[1], (unsigned long long)before, (unsigned long long)to,
           trc, early ? "before it (control)" : "after it");
    printf("  table: st_size=%llu (want %llu), row epoch=%llu, latest-epoch note=%llu (after ftruncate: %llu, server %llu)\n",
           (unsigned long long)table_size(), (unsigned long long)to, (unsigned long long)table_epoch(),
           (unsigned long long)efs_client_epoch_get(INO), (unsigned long long)ep_after, (unsigned long long)srv.epoch);
    assert(trc == EFS_OK);
    int bad = (table_size() != to || table_epoch() != ep_after) << 1;
    if (!strcmp(what, "stat")) {
        struct efs_inode r;
        assert(efs_client_stat_ino(INO, &r) == EFS_OK);
        printf("  stat_ino (table answer, no request): %llu\n", (unsigned long long)r.size);
        usleep(1000000);
        printf("  table 1 s later, no new reply: %llu\n", (unsigned long long)table_size());
        assert(efs_client_stat_open(INO, &r) == EFS_OK);
        printf("  stat_open (asks the server): %llu; table after it: %llu\n", (unsigned long long)r.size,
               (unsigned long long)table_size());
        bad |= r.size != to;
    } else if (to < before) {
        show_read("first", 0);
        bad |= last_got != 0;
        show_read("again", 0);
        bad |= last_got != 0;
        printf("  table after the reads: %llu\n", (unsigned long long)table_size());
    } else {
        show_read("first", before);
        bad |= last_got != 4096 || out[0] != 0;
        printf("  table after it: %llu\n", (unsigned long long)table_size());
    }
    return bad;
}
'''
S = S.replace("static void release_old_reply(void)\n{", "static void release_old_reply_of(pthread_t t);\nstatic void release_old_reply(void)\n{", 1)
S = S.replace("int main(int argc", "static void release_old_reply_of(pthread_t t)\n{\n    pthread_mutex_lock(&mu);\n    released = 1;\n    pthread_cond_broadcast(&cv);\n    pthread_mutex_unlock(&mu);\n    assert(!pthread_join(t, NULL));\n}\nint main(int argc")
ns['STUBS'] = S
CS = 131072
ARMS = [(k, 'shrunk', CS, to, e) for k in ('getattr', 'lookup') for to in (0, CS) for e in (0, 1)] + [(k, w, CS, 0, e) for k in ('getattr', 'lookup') for w in ('stat', 'read') for e in (0, 1)] + \
       [(k, w, CS, 4 * CS, 0) for k in ('getattr', 'lookup') for w in ('stat', 'read')]
failed = []
with tempfile.TemporaryDirectory() as d:
    exe = ns['build'](Path(d))
    for arm in ARMS:
        env = dict(os.environ)
        env.pop('K564_BASE_ONLY', None)
        if arm[3] > arm[2] and arm[1] == 'read':
            env['K564_BASE_ONLY'] = '1'
        r = subprocess.run([exe] + [str(x) for x in arm], capture_output=True, text=True, timeout=60, env=env)
        print(r.stdout.rstrip())
        print('  -> arm %s %s %d->%d early=%d rc=%d %s' % (arm + (r.returncode, r.stderr.strip()[-300:])))

        if r.returncode:
            failed.append((arm, r.returncode))

# Part 2: the size a REPORT claims while the table's size (its upper cap) is wrong.
k201 = root / 'tests/test_k201_ordered_size.py'
k = k201.read_text()
mark = ' struct round r={0};const uint32_t high[2]={1,2}'
k = k.replace(mark, ''' struct round r={0};
 {const uint32_t z[1]={0};const uint64_t caps[2]={CS,4*CS};const uint32_t len[2]={5,CS};
  for(int w=0;w<2;w++)for(int c=0;c<2;c++){begin("late-attr");struct dcache_ent *e=landed(7,0,len[w]);e->wend=len[w];
   shape(&r,z,1);r.cap[0]=caps[c];claim(&r);
   printf("claim: written %u bytes at 0, table size %llu, published 0 -> REPORT size %llu\\n",len[w],
          (unsigned long long)caps[c],(unsigned long long)r.ir[0].size);}
  exit(0);}
 const uint32_t high[2]={1,2}''', 1)
sys.path.insert(0, str(root / 'tests'))
try:
    assert 'late-attr' in k, 'K201 harness differs'
    exec(compile(k, str(k201), 'exec'), {'__file__': str(k201), '__name__': '__main__'})
except SystemExit as e:
    if e.code not in (None, 0):
        raise
if failed:
    raise SystemExit('K564 failed arms (caller=1, table=2): %s' % failed)
print('K564 PASS: all %d caller and table checks' % len(ARMS))
