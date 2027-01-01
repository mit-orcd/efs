"""Instrument disposable Raft sources for an IOR admission experiment only.

Use one freshly started daemon, one local Raft disk and fresh groups 0/2
per working directory. All times use the daemon's monotonic clock. The
Raft core already serializes a group's updates. The disk writes and
watermark assignments here run under the disk lock. Rows are emitted
after orderly shutdown only. Missing events remain zero.
"""
from pathlib import Path


def add_commit_probe():
    if Path('.git').exists():
        raise RuntimeError('Use only on a private unpacked source tree')
    raft = Path('src/raft/raft.c')
    wal = Path('src/raft/raft_log.c')
    contents = {p: p.read_text() for p in (raft, wal)}

    def edit(p, old, new):
        if contents[p].count(old) != 1:
            raise RuntimeError('Check Raft instrumentation anchor: ' + old[:70])
        contents[p] = contents[p].replace(old, new)

    common = r'''
#include "efs/meta_cmd.h"
#include <time.h>
#include <inttypes.h>
static uint64_t admit_log_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec*1000000000ull + (uint64_t)t.tv_nsec;
}
static int admit_log_ticket(const uint8_t *cmd, uint32_t size)
{
    return size && cmd && (cmd[0] == EFS_MD_CMD_PUT_TICKET_ADMIT ||
                           cmd[0] == EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH);
}
#define ADMIT_LOG_CAP 131072u
'''
    header = '#include "efs/telemetry.h"'
    edit(raft, header, header + common + r'''
#define ADMIT_LOG_MAX_INDEX 1048576u
enum admit_stage { AD_APPEND0, AD_APPEND1, AD_SEND, AD_ACK, AD_DURABLE,
                   AD_COMMIT, AD_APPLY0, AD_APPLY1, AD_STAGES };
struct admit_log_row {
    uint64_t term, idx, ns[AD_STAGES];
    unsigned group;
};
static struct admit_log_row ad_rows[ADMIT_LOG_CAP];
static uint32_t ad_slot[2][ADMIT_LOG_MAX_INDEX];
static unsigned ad_count;
static struct admit_log_row *ad_new(unsigned group, uint64_t term, uint64_t idx)
{
    unsigned k=__atomic_fetch_add(&ad_count,1,__ATOMIC_RELAXED);
    if (k>=ADMIT_LOG_CAP || idx>=ADMIT_LOG_MAX_INDEX || (group!=0 && group!=2))
        return NULL;
    struct admit_log_row *a=&ad_rows[k];
    a->idx=idx;
    a->group=group;
    a->term=term;
    ad_slot[group/2][idx]=k+1;
    a->ns[AD_APPEND0]=admit_log_now();
    return a;
}
/* A successful AE enqueue, follower match, durability notification or
 * commit may cover an entire prefix. Stamp the FIRST covering event. */
static void ad_range(unsigned group, uint64_t term, uint64_t lo, uint64_t hi, unsigned stage)
{
    uint64_t now=0;
    if (group!=0 && group!=2) return;
    for (uint64_t i=lo; i<=hi && i<ADMIT_LOG_MAX_INDEX; i++) {
        unsigned k=ad_slot[group/2][i];
        if (!k) continue;
        struct admit_log_row *a=&ad_rows[k-1];
        if (term!=a->term || a->ns[stage]) continue;
        if (!now) now=admit_log_now();
        a->ns[stage]=now;
    }
}
__attribute__((destructor)) static void ad_dump(void)
{
    if(!getenv("EFS_STORE_ROOT"))return;
    FILE *f=fopen("admit-raft.tsv","wx");
    if (!f) return;
    fprintf(f,"group\tterm\tidx\tappend0\tappend1\tsend\tack\tdurable\tcommit\tapply0\tapply1\n");
    if (ad_count>ADMIT_LOG_CAP) fprintf(f,"OVERFLOW\n");
    for (unsigned i=0;i<ad_count && i<ADMIT_LOG_CAP;i++) {
        struct admit_log_row *a=&ad_rows[i];
        fprintf(f,"%u\t%" PRIu64 "\t%" PRIu64,a->group,a->term,a->idx);
        for (unsigned j=0;j<AD_STAGES;j++) fprintf(f,"\t%" PRIu64,a->ns[j]);
        fputc('\n',f);
    }
    if (fclose(f)) perror("admit-raft.tsv");
}
''')
    append = '    rc = r->store->append(r->store_ctx, idx, term, cmd, clen);'
    edit(raft, append, '''    struct admit_log_row *ad_trace=admit_log_ticket(cmd,clen) ? ad_new(r->group,term,idx) : NULL;
''' + append + '''
    if (ad_trace) ad_trace->ns[AD_APPEND1]=admit_log_now();''')
    send = '        if (m.nentries && BO_ON()) {'
    edit(raft, send, '''        if (m.nentries) ad_range(r->group,r->current_term,ni,ni+m.nentries-1,AD_SEND);
''' + send)
    ack = '        uint64_t old_match = r->match_index[in->from];'
    edit(raft, ack, ack + '''
        if (in->match_index>old_match)
            ad_range(r->group,r->current_term,old_match+1,in->match_index,AD_ACK);''')
    durable = '    if (idx > r->durable_idx)\n        r->durable_idx = idx;'
    edit(raft, durable, '''    if (idx>r->durable_idx)
        ad_range(r->group,r->current_term,r->durable_idx+1,idx,AD_DURABLE);
''' + durable)
    commit = '            r->commit_index = n;'
    edit(raft, commit, '''            ad_range(r->group,r->current_term,r->commit_index+1,n,AD_COMMIT);
''' + commit)
    apply = '            rc = r->apply(r->app, idx, term, cmd, clen);'
    edit(raft, apply, '''            ad_range(r->group,term,idx,idx,AD_APPLY0);
''' + apply + '''
            ad_range(r->group,term,idx,idx,AD_APPLY1);''')
    edit(wal, header, header + common + r'''
struct ad_wal_row {
    uint64_t term, idx, end, write0, write1, sync0, sync1;
    unsigned group;
};
static struct ad_wal_row ad_wal_rows[ADMIT_LOG_CAP];
static unsigned ad_wal_count, ad_wal_next;
/* Only assign a barrier if its immutable logical byte watermark covers
 * our complete record. Appends while fdatasync ran await the next round. */
static void ad_wal_cover(uint64_t through, uint64_t start, uint64_t finish)
{
    while (ad_wal_next<ad_wal_count && ad_wal_next<ADMIT_LOG_CAP) {
        struct ad_wal_row *a=&ad_wal_rows[ad_wal_next];
        if (a->end>through) break;
        a->sync0=start;
        a->sync1=finish;
        ad_wal_next++;
    }
}
__attribute__((destructor)) static void ad_wal_dump(void)
{
    if(!getenv("EFS_STORE_ROOT"))return;
    FILE *f=fopen("admit-wal.tsv","wx");
    if (!f) return;
    fprintf(f,"group\tterm\tidx\twrite0\twrite1\tsync0\tsync1\n");
    if (ad_wal_count>ADMIT_LOG_CAP) fprintf(f,"OVERFLOW\n");
    for (unsigned i=0;i<ad_wal_count && i<ADMIT_LOG_CAP;i++) {
        struct ad_wal_row *a=&ad_wal_rows[i];
        fprintf(f,"%u\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64
                  "\t%" PRIu64 "\t%" PRIu64 "\n",a->group,a->term,a->idx,
                  a->write0,a->write1,a->sync0,a->sync1);
    }
    if (fclose(f)) perror("admit-wal.tsv");
}
''')
    write = '    int rc = log_write_locked(d, type, g->group, a, b, cmd, clen);'
    edit(wal, write, '''    uint64_t ad_write=type==RAFT_REC_ENTRY && admit_log_ticket(cmd,clen) ? admit_log_now() : 0;
''' + write + '''
    if (ad_write && rc==EFS_OK) {
        unsigned i=ad_wal_count++;
        if (i<ADMIT_LOG_CAP)
            ad_wal_rows[i]=(struct ad_wal_row){b,a,d->base+d->bytes,ad_write,admit_log_now(),0,0,g->group};
    }''')
    sync = '            if (fdatasync(d->fd) != 0) {'
    edit(wal, sync, '            uint64_t ad_sync=admit_log_now();\n' + sync)
    success = '''                pthread_mutex_lock(&d->mu);
                if (d->sync_done < want)
                    d->sync_done = want;
                if (d->synced_bytes < cover)'''
    edit(wal, success, '''                uint64_t ad_synced=admit_log_now();
                pthread_mutex_lock(&d->mu);
                ad_wal_cover(d->base+cover,ad_sync,ad_synced);
                if (d->sync_done < want)
                    d->sync_done = want;
                if (d->synced_bytes < cover)''')
    for p, body in contents.items():
        p.write_text(body)


add_commit_probe()
