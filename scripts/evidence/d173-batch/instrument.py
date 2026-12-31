#!/usr/bin/env python3
"""Instrument an unpacked EFS test build. Never modify a checkout."""
from pathlib import Path
import sys

root = Path.cwd()
if (root / ".git").exists() or not (root / "src/raft/raft_log.c").is_file():
    sys.exit("run in a fresh git archive, outside the checkout")
changes = {}


def edit(file, old, new):
    path = root / "src" / file
    src = changes.get(path, path.read_text())
    if src.count(old) != 1:
        sys.exit(f"{file}: expected one occurrence of {old[:80]!r}")
    changes[path] = src.replace(old, new)


# Fixed space. No printing, allocation, extra disk writes or mutex in the
# measured region. One monotonic clock per member. No cross-VM subtraction.
header = '''
#include "efs/batch_obs.h"
void d173_event(unsigned kind, uint64_t a, uint64_t b, uint64_t c,
                uint64_t d, uint64_t e, uint64_t f);
void d173_dump(void);
#define STAMP() efs_batch_obs_now_us()
'''
edit("common/batch_obs.c", "int efs_batch_obs_on;", r'''
int efs_batch_obs_on;
enum { D173_LIMIT = 524288 };
struct d173_row { uint64_t kind, us, a, b, c, d, e, f; };
static struct d173_row d173_rows[D173_LIMIT];
static unsigned d173_used;
void d173_event(unsigned kind, uint64_t a, uint64_t b, uint64_t c,
                uint64_t d, uint64_t e, uint64_t f)
{
    uint64_t t = efs_batch_obs_now_us();
    unsigned slot = __atomic_fetch_add(&d173_used, 1, __ATOMIC_RELAXED);
    if (slot < D173_LIMIT)
        d173_rows[slot] = (struct d173_row){kind,t,a,b,c,d,e,f};
}
void d173_dump(void)
{
    const char *path = getenv("D173_EVENTS");
    if (!path) return;
    unsigned n = __atomic_load_n(&d173_used, __ATOMIC_RELAXED);
    FILE *out = fopen(path, "wbx");
    if (!out) { perror("d173 trace"); return; }
    if (n > D173_LIMIT || fwrite(d173_rows, sizeof(*d173_rows), n, out) != n ||
        fclose(out)) fprintf(stderr, "d173 trace incomplete n=%u\n", n);
    else fprintf(stderr, "d173 trace complete n=%u\n", n);
}
''')
# Written only at normal shutdown, after the teardown thread has joined.
edit("server/efsd.c", "    /* A report still blocked",
     "    d173_dump();\n    /* A report still blocked")
# Count only Raft ENTRY records. Keep both the ordinal and end offset.
edit("raft/raft_log.c", "        d->obs_entries++;", """        d->obs_entries++;
        d173_event('L', group, b, a, d->obs_entries, d->base+d->bytes, clen ? cmd[0] : 0);""")
edit("raft/raft_log.c", "            if (fdatasync(d->fd) != 0) {",
     """            uint64_t probe_begin = STAMP();
            if (fdatasync(d->fd) != 0) {
                d173_event('!', 1, entries, 0, 0, 0, 0);""")
edit("raft/raft_log.c", """                pthread_mutex_lock(&d->mu);
                if (d->sync_done < want)""",
     """                uint64_t probe_end = STAMP();
                pthread_mutex_lock(&d->mu);
                d173_event('S', d->obs_synced_entries, entries, d->base+cover,
                           probe_begin, probe_end, d->base+d->synced_bytes);
                if (d->sync_done < want)""")
edit("raft/raft_log.c", "    if (BO_ON()) d->obs_synced_entries = d->obs_entries;",
     """    d173_event('!', 2, d->obs_entries, 0, 0, 0, 0);
    if (BO_ON()) d->obs_synced_entries = d->obs_entries;""")
# Preserve the existing short-circuit old/current WAL sync order. Record a
# logical barrier covering WAL records, not a count of key-value mutations.
edit("kv/kv_wal.c", "        target = w->appended;", """        target = w->appended;
        uint64_t probe_prior = w->synced, probe_switch = w->old_last;""")
edit("kv/kv_wal.c", "        rc = (old < 0 || fdatasync(old) == 0) && fdatasync(fd) == 0 ? EFS_OK : EFS_ERR_IO;",
     """        uint64_t probe_begin = STAMP();
        rc = (old < 0 || fdatasync(old) == 0) && fdatasync(fd) == 0 ? EFS_OK : EFS_ERR_IO;
        d173_event(rc == EFS_OK ? 'K' : '!', probe_prior, target,
                   old >= 0, probe_switch, probe_begin, 0);""")
# A peer's Raft match, never the transport reply. All D/A/C events used
# for a create are emitted on the same leader that proposed it.
edit("raft/raft.c", "        uint64_t old_match = r->match_index[in->from];",
     """        uint64_t old_match = r->match_index[in->from];
        if (in->match_index > old_match)
            d173_event('A', r->group, r->current_term, old_match, in->match_index,
                       in->from, r->id);""")
edit("raft/raft.c", """    if (idx > r->durable_idx)
        r->durable_idx = idx;""",
     """    if (idx > r->durable_idx) {
        d173_event('D', r->group, r->current_term, r->durable_idx, idx, r->id, 0);
        r->durable_idx = idx;
    }""")
edit("raft/raft.c", "            r->commit_index = n;",
     """            d173_event('C', r->group, r->current_term, r->commit_index, n, bits, r->id);
            r->commit_index = n;""")
edit("raft/raft.c", "        r->last_applied = idx;\n",
     "        r->last_applied = idx;\n        d173_event('I', r->group, term, idx, 0, 0, 0);\n")
edit("server/raft_host.c", """    uint8_t cmd[HOST_CMD_MAX+EFS_META_SYMLINK_MAX+4];""",
     """    uint64_t probe_enter = STAMP();
    uint8_t cmd[HOST_CMD_MAX+EFS_META_SYMLINK_MAX+4];""")
edit("server/raft_host.c", """        if (rc == EFS_OK)
            rc = host_propose(h, dg, cmd, clen, &idx, &term, &hint);
        if (rc == EFS_OK)
            rc = host_wait_verdict(h, dg, idx, term, &hint);
        /* Coverage comes only""",
     """        uint64_t probe_propose = STAMP();
        if (rc == EFS_OK)
            rc = host_propose(h, dg, cmd, clen, &idx, &term, &hint);
        uint64_t probe_return = STAMP();
        if (rc == EFS_OK)
            rc = host_wait_verdict(h, dg, idx, term, &hint);
        if (rc == EFS_OK && S_ISREG(mode) && name[0] == 'f') {
            uint64_t id = strtoull(name + 1, NULL, 10);
            d173_event('F', dg, term, idx, probe_propose, probe_return, id);
            d173_event('B', dg, term, idx, probe_enter, parent, id);
        }
        /* Coverage comes only""")
# Optional second experiment. Record the handoff to the member outbox
# of each successfully queued data window, including retransmissions.
view_waits = sys.argv[1:] == ["--follower", "--view-waits"]
if view_waits or sys.argv[1:] == ["--follower"]:
    # Observe only data and successful non-probe positive matches. No wire
    # bytes change. The same key can recur, so the reader checks FIFO order.
    host = "server/raft_host.c"
    raft = "raft/raft.c"
    marker = "static void host_sender_take(struct host_outbox *tx, int priority, int index,"
    edit(host, marker, """
static void d173_frame(unsigned stage, const uint8_t *p, uint32_t len)
{
    if (len < EFS_WIRE_RAFT_HDR_LEN) return;
    uint64_t first = 0, last = 0;
    if (p[0] == EFS_RAFT_MSG_AE_REQ && rd32be(p+76)) {
        first = rd64be(p+44)+1;
        last = first+rd32be(p+76)-1;
    } else if (p[0] == EFS_RAFT_MSG_AE_REP && !p[2] && (p[3]&1)) {
        last = rd64be(p+68);
    }
    if (last) d173_event(stage, p[1], rd32be(p+4), rd32be(p+8),
                         first, last, rd64be(p+28));
}

""" + marker)
    for tag, old, arg in [
        ("E", "    if (outbox_is_ae_rep(heap, len) &&", "heap, len"),
        ("W", "                if (efs_conn_send_msg(pc, EFS_MSG_RAFT, bufs[sent],",
         "bufs[sent], lens[sent]"),
        ("Y", "                BO_COUNT(BO_WIRE_SENT);", "bufs[sent], lens[sent]"),
        ("O", "                if (pc->last_recv_chan == EFS_CONN_RDMA) {",
         "bufs[acked], lens[acked]"),
        ("R", "    if (host_read_control(h,payload,plen)) return EFS_OK;", "payload, plen"),
        ("G", "            if (BO_ON() && local[i].queued_us)", "local[i].buf, local[i].len"),
    ]:
        indent = old[:len(old)-len(old.lstrip())]
        edit(host, old, f"{indent}d173_frame('{tag}', {arg});\n" + old)
    edit(raft, "        rc = efs_raft_recv(r, &msgs[i]);", """
        if (msgs[i].type == EFS_RAFT_MSG_AE_REQ && msgs[i].nentries)
            d173_event('J', r->group, msgs[i].from, r->id, msgs[i].prev_index+1,
                       msgs[i].prev_index+msgs[i].nentries, msgs[i].last_log_index);
        rc = efs_raft_recv(r, &msgs[i]);""")
    paired = "efs_raft_try_recv_pair(" in (root / "src" / raft).read_text()
    if paired:
        edit(raft, "struct recv_replies {", "struct recv_replies {\n    unsigned probe_other;")
        edit(raft, "    int ar = efs_raft_recv(a, ma);", """
    qa.probe_other = b->group + 1;
    d173_event('J', a->group, ma->from, a->id, ma->prev_index+1,
               ma->prev_index+ma->nentries, ma->last_log_index);
    int ar = efs_raft_recv(a, ma);""")
        edit(raft, "    int br = efs_raft_recv(b, mb);", """
    d173_event('J', b->group, mb->from, b->id, mb->prev_index+1,
               mb->prev_index+mb->nentries, mb->last_log_index);
    int br = efs_raft_recv(b, mb);""")
    edit(raft, "    r->recv_persisting = 1;", """    r->recv_persisting = 1;
    uint64_t probe_persist = STAMP();""")
    edit(raft, "    r->recv_persisting = 0;", """    d173_event('P', r->group, probe_persist, rc, 0, 0, 0);
    r->recv_persisting = 0;""")
    if paired:
        edit(raft, "probe_persist, rc, 0, 0, 0);",
             "probe_persist, rc, r->recv_replies ? r->recv_replies->probe_other : 0, 0, 0);")
    # Snapshot the old outstanding interval before the new one is installed.
    edit(raft, "            BO_COUNT(why);", """            BO_COUNT(why);
            d173_event('U', r->group, to, r->ae_inflight[to], r->ae_inflight_end[to],
                       r->ticks-r->ae_inflight_tick[to], why==BO_AE_TIMEOUT);
            d173_event('T', r->group, r->current_term, ni, ni+m.nentries-1, to, r->id);""")
    edit(raft, "        if (in->success && r->ae_inflight[in->from])", """
        d173_event('Z', r->group, in->from, r->ae_inflight[in->from],
                   r->ae_inflight_end[in->from], in->match_index, in->success);
        if (in->success && r->ae_inflight[in->from])""")
    # The pump may be busy with either group's persistence while the other
    # group's data or replies accumulate. Record slow non-receive sections.
    for tag, begin, end in [
        (1, "        host_beat_progress(h);\n        pthread_mutex_lock(&h->mu);\n        if (batch_obs)",
         "        if (batch_obs) BO_HIST(BH_PUMP_LOCK_US,"),
        (2, "        if(kv_worker.started) {", "        if(!dispatched)host_publish_cursor("),
        (3, "        host_snap_import_pump(h);", "        host_obs_roles_report(h, roles, nroles);"),
    ]:
        edit(host, begin, f"        uint64_t probe_{tag}=STAMP();\n" + begin)
        edit(host, end, f"        if (STAMP()-probe_{tag}>=100) d173_event('X', {tag}, probe_{tag}, 0,0,0,0);\n"+end)
    if view_waits:
        # X4 brackets a slow write lock acquisition inside Raft apply.
        # X5 brackets only the part of discovery known to hold a read lock.
        # No pointer values are written to the event file.
        header += """
extern _Thread_local uint64_t d173_apply_index, d173_apply_group, d173_discovery;
unsigned d173_same_view(void *);
"""
        edit("common/batch_obs.c", "enum { D173_LIMIT", """
_Thread_local uint64_t d173_apply_index, d173_apply_group, d173_discovery;
unsigned d173_same_view(void *view)
{
    static void *first;
    void *expected = NULL;
    return __atomic_compare_exchange_n(&first, &expected, view, 0,
                                       __ATOMIC_RELAXED, __ATOMIC_RELAXED) ||
           expected == view;
}
enum { D173_LIMIT""")
        edit(raft, "            rc = r->apply(r->app, idx, term, cmd, clen);", """
            d173_apply_index = idx;
            d173_apply_group = r->group;
            rc = r->apply(r->app, idx, term, cmd, clen);
            d173_apply_index = 0;""")
        marker = "                rc = efs_kv_lsm_scan_work(h->kv, inode_prefix, sizeof(inode_prefix),"
        edit(host, marker, "                d173_discovery = (uint64_t)group + 1;\n" + marker)
        marker = "                        orphan_scan_cb, &scan, resume, &n);"
        edit(host, marker, marker + "\n                d173_discovery = 0;")
        edit("kv/kv_lsm_internal.h", """    if (o->depth++ == 0) {
        pthread_rwlock_wrlock(&l->view_rw);""", """    if (o->depth++ == 0) {
        uint64_t probe_start = d173_apply_index ? STAMP() : 0;
        pthread_rwlock_wrlock(&l->view_rw);
        if (probe_start) {
            uint64_t acquired = STAMP();
            if (acquired - probe_start >= 100)
                d173_event('X', 4, probe_start, acquired, d173_apply_group,
                           d173_apply_index, d173_same_view(&l->view_rw));
        }""")
        edit("kv/kv_lsm.c", """    int rc=merge_scan(l,0,prefix,plen,start,slen,cb,user,&bound);
    lsm_runlock(l,shared);""", """    uint64_t probe_read = d173_discovery && shared ? STAMP() : 0;
    int rc=merge_scan(l,0,prefix,plen,start,slen,cb,user,&bound);
    uint64_t probe_end = probe_read ? STAMP() : 0;
    lsm_runlock(l,shared);
    if (probe_read)
        d173_event('X', 5, probe_read, probe_end, d173_discovery-1,
                   bound.consumed, d173_same_view(&l->view_rw));""")
# Long operation runs overflow the general event buffer. In cleanup mode
# keep only REAP_MULTI apply intervals, in the existing eight-word format.
elif sys.argv[1:] == ["--reap"]:
    edit("common/batch_obs.c", "    uint64_t t = efs_batch_obs_now_us();\n    unsigned slot =",
         """    if (kind != 'Y') return;
    uint64_t t = efs_batch_obs_now_us();
    unsigned slot =""")
    marker = "    int scope_rc=efs_kv_lsm_apply_begin(h->kv);"
    edit("server/raft_host.c", marker,
         """    uint64_t reap_start = clen >= 3 && cmd[0] == EFS_MD_CMD_REAP_MULTI ? STAMP() : 0;
""" + marker)
    marker = "    /* A successful CREATE/APPEND means this replica's KV has the row."
    edit("server/raft_host.c", marker,
         """    if (reap_start)
        d173_event('Y', reap_start, g->group, index, ((unsigned)cmd[1]<<8)|cmd[2], ret, term);
""" + marker)
elif sys.argv[1:] == ["--send"]:
    edit("raft/raft.c", "            BO_COUNT(why);", """            BO_COUNT(why);
            d173_event('T', r->group, r->current_term, ni, ni+m.nentries-1, to, r->id);""")
elif sys.argv[1:]:
    sys.exit("usage: instrument.py [--reap | --send | --follower [--view-waits]]")
for path, source in changes.items():
    path.write_text((header if path.name != "batch_obs.c" else "") + source)
    print(path.relative_to(root))
