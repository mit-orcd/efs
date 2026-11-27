#!/usr/bin/env python3
"""Temporary R3 trace: one stderr line per client attribute decision, when EFS_R3_TRACE is set. Apply to a scratch tree only.
usage: trace_patch.py TREE"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(path, old, new):
    p = root / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old[:70])
    p.write_text(s.replace(old, new))


# which kind of ownership makes an inode "unpublished"
edit('src/client/write.c', 'int efs_client_ino_has_unpublished_data(efs_ino_t ino)\n{', r'''void r3_dirty(efs_ino_t ino, char *out, size_t n)
{
    pthread_mutex_lock(&g_client.dirty_mu);
    struct ino_dirty *r = idirty_find(ino);
    int pub = pub_has_locked(ino), pin = efs_dcache_ino_pinned(ino);
    int marked = r ? r->ino_marked : -1;
    unsigned long long chunks = r ? (unsigned long long)r->chunk_count : 0;
    unsigned long long age = 0;
    if (r) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        age = (unsigned long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000 - r->since_ms;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    snprintf(out, n, "rec=%d marked=%d chunks=%llu age_ms=%llu pub=%d dcache_pin=%d mtime_pin=%d", r != NULL, marked, chunks,
             age, pub, pin, efs_client_mtime_is_pinned(ino));
}

int efs_client_ino_has_unpublished_data(efs_ino_t ino)
{''')

HDR = r'''void r3_dirty(efs_ino_t ino, char *out, size_t n);
static void r3_row(const char *where, const struct efs_inode *rpc, const struct efs_inode *local)
{
    if (!getenv("EFS_R3_TRACE") || !S_ISREG((local ? local : rpc)->mode)) return;
    char d[200];
    efs_ino_t ino = rpc ? rpc->ino : local->ino;
    r3_dirty(ino, d, sizeof(d));
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    fprintf(stderr, "R3 %lld.%03ld %s ino=%llu rpc=%lld/%lld local=%lld/%lld %s\n", (long long)ts.tv_sec, ts.tv_nsec / 1000000,
            where, (unsigned long long)ino, rpc ? (long long)rpc->size : -1LL, rpc ? (long long)rpc->mtime : -1LL,
            local ? (long long)local->size : -1LL, local ? (long long)local->mtime : -1LL, d);
}

static void adopt_rpc_inode(const struct efs_inode *rpc)
{'''
edit('src/client/ops.c', 'static void adopt_rpc_inode(const struct efs_inode *rpc)\n{', HDR)
edit('src/client/ops.c', '''    struct efs_inode local;
    if (efs_export_get_inode(&g_client.export, rpc->ino, &local) != 0) {
        (void)efs_export_upsert_inode(&g_client.export, rpc);''', '''    struct efs_inode local;
    if (efs_export_get_inode(&g_client.export, rpc->ino, &local) != 0) {
        r3_row("adopt-new", rpc, NULL);
        (void)efs_export_upsert_inode(&g_client.export, rpc);''')
edit('src/client/ops.c', '        int local_dirty = efs_client_ino_has_unpublished_data(rpc->ino);\n',
     '        r3_row("adopt", rpc, &local);\n        int local_dirty = efs_client_ino_has_unpublished_data(rpc->ino);\n')
edit('src/client/ops.c', '''    if (have && dirty) {
        /* Pending writes own''', '''    if (have) r3_row("overlay", child, &local);
    if (have && dirty) {
        /* Pending writes own''')
edit('src/client/ops.c', '''    rpc_ok = efs_client_rpc_getattr(g_client.export_id, ino, &rpc);
    if (!have && rpc_ok != EFS_OK)''', '''    rpc_ok = efs_client_rpc_getattr(g_client.export_id, ino, &rpc);
    if (have && rpc_ok == EFS_OK) r3_row("stat_open", &rpc, &local);
    if (!have && rpc_ok != EFS_OK)''')
edit('src/client/efs_fuse/getattr.c', '''        if (lookup_memo_take((efs_ino_t)ino, &row)) {
''', '''        if (lookup_memo_take((efs_ino_t)ino, &row)) {
            if (getenv("EFS_R3_TRACE") && S_ISREG(row.mode))
                fprintf(stderr, "R3 memo-hit ino=%llu size=%lld mtime=%lld\\n", (unsigned long long)row.ino,
                        (long long)row.size, (long long)row.mtime);
''')
print('patched', root)
