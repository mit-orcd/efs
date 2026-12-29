# K121: client prints for the "putid miss" line after a replay. usage: miss_print.py TREE (test builds only; no logic)
import sys, pathlib
p = pathlib.Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()


def edit(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


edit('''static void report_retry_without_identity(efs_ino_t ino, uint32_t ci)
{
    if (dcache_pending_of(ino, ci))''', '''static void k121_state(const char *at, efs_ino_t ino, uint32_t ci);
static void report_retry_without_identity(efs_ino_t ino, uint32_t ci)
{
    k121_state("miss", ino, ci);
    if (dcache_pending_of(ino, ci))''')
edit('''static int dcache_pending_of(efs_ino_t ino, uint32_t ci)
{
    int pending;''', '''static void k121_state(const char *at, efs_ino_t ino, uint32_t ci)
{
    dcache_ensure();
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(slot));
    struct dcache_ent *e = dcache_find_meta(slot, ino, ci);
    if (!e)
        fprintf(stderr, "K121 %s ino=%llu ci=%u no-entry\\n", at, (unsigned long long)ino, ci);
    else
        fprintf(stderr, "K121 %s ino=%llu ci=%u dirty=%d stalled=%d snapshots=%d owned=%d keep=%d object=%llx/%llu "
                "committed=%llx/%llu snap_seq=%llu wend=%u\\n", at, (unsigned long long)ino, ci, !!e->dirty,
                !!e->stalled, (int)e->snapshots, !!efs_writer_state_owned(e->writer), !!dcache_keep_on_drop(e),
                (unsigned long long)e->object_gen, (unsigned long long)e->object_seq,
                (unsigned long long)e->committed_object, (unsigned long long)e->committed_seq,
                (unsigned long long)e->snap_seq, (unsigned)e->wend);
    pthread_mutex_unlock(dcache_mu(slot));
}

static int dcache_pending_of(efs_ino_t ino, uint32_t ci)
{
    int pending;''')
edit('''            rc = report_send_records(crecs, cn, irecs, in, sync, &pubid);
''', '''            rc = report_send_records(crecs, cn, irecs, in, sync, &pubid);
            for (uint32_t k = 0; k < cn; k++)
                fprintf(stderr, "K121 send ino=%llu ci=%u gen=%llx rc=%d sync=%d thread=%lu\\n",
                        (unsigned long long)crecs[k].ino, crecs[k].chunk_index,
                        (unsigned long long)crecs[k].chunk_generation, rc, sync, (unsigned long)pthread_self());
''', s.count('            rc = report_send_records(crecs, cn, irecs, in, sync, &pubid);\n'))
p.write_text(s)
print('printed', p)
