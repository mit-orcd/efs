#!/usr/bin/env python3
"""K190, evidence only, never merged: log lines for the 3.15 s writer-view wait, in a throwaway copy of the tree.

view_trace.py TREE     after epoch_refusal_log.py TREE and ../k208/view_path_patch.py TREE; then build, and run the
                       series with EFS_REPORT_DBG=1 (view_trace_sum.py reads the logs)

Client: each writer-view ask and answer, each REPORT send and answer. Server: each served view and the site of each
BUSY (with the row's and the lane's epoch), each change of a lane's content epoch with its cause, each truncate, each
sweep decision and TRUNC_SWEEP proposal, each REPORT answer. The tree's truncate_series.py then keeps every run's logs.
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])
files = {}


def sub(name, old, new, count=1):
    s = files.setdefault(name, (tree / name).read_text())
    assert s.count(old) == count, (name, s.count(old), old)
    files[name] = s.replace(old, new)


def after(name, anchor, lines, count=1):
    sub(name, anchor, anchor + lines, count)


def before(name, anchor, lines, count=1):
    sub(name, anchor, lines + anchor, count)


def p(fmt, *args):
    return 'fprintf(stderr, "vt: %s\\n", %s);' % (fmt, ', '.join(args))


U = '(unsigned long long)'

# ---- client
rpc = 'src/client/inode_rpc.c'
after(rpc, '''        if (efs_conn_send_msg(conn, EFS_MSG_INODE_WRITER_VIEW, &req, sizeof(req))) {
            efs_client_conn_drop(nid, conn);
            return EFS_ERR_NET;
        }
        uint8_t type = 0;
        uint32_t len = 0;
        void *payload = NULL;
        /* K106: a read; a halted member's cut fails the receive and the same view is asked of another voter. */
        efs_client_conn_await_reply(nid, conn);
        if (efs_conn_recv_msg(conn, &type, &payload, &len)) {
            free(payload);
            efs_client_conn_drop(nid, conn);
            rpc_retry_peer(shard, nid, &target, &skip, 1);
''', '            ' + p('ask ino=%llu ci=%u attempt=%u node=%u status=transport epoch=0', U + 'ino', 'ci', 'attempt',
                      '(unsigned)nid') + '\n')
before(rpc, '''        if (reply.status == EFS_INODE_RPC_NOT_PRIMARY && reply.primary_id &&
            reply.primary_id != nid) {
            target = reply.primary_id;
            continue;
        }
        if (reply.status == EFS_INODE_RPC_NOT_PRIMARY) {
            if (rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        if (reply.status == EFS_INODE_RPC_BUSY) {''',
       '        ' + p('ask ino=%llu ci=%u attempt=%u node=%u status=%u epoch=%llu', U + 'ino', 'ci', 'attempt',
                      '(unsigned)nid', '(unsigned)reply.status', U + 'reply.authority_epoch') + '\n')
after(rpc, '''    int rc = rpc_send_recv_dual(EFS_MSG_REPORT_CHUNKS, buf, wire_len,
                                EFS_MSG_REPORT_CHUNKS_REPLY, &r, sizeof(r),
                                recv_ms);
''', '    ' + p('send ino=%llu count=%u ci=%u epoch=%llu pub=%llu rc=%d status=%d', U + '(count ? recs[0].ino : 0)',
                'count', '(count ? recs[0].chunk_index : 0)', U + '(count ? recs[0].publish_epoch : 0)',
                U + '(pubid ? pubid->seq : 0)', 'rc', '(rc == EFS_OK ? (int)r.status : -1)') + '\n')

# ---- server: the chunk writer view, one tag per BUSY exit
lanes = 'src/meta/meta_apply/lanes.c'
VT = lambda site: p('busy site=' + site + ' ino=%llu ci=%u attempt=%u rc=%d', U + 'ino', 'ci', 'attempt', 'rc')
for call, site in (('int rc = efs_meta_get_writer_view_tx(kv, ino, gen, coord, ctx, &view);', 'view-first'),
                   ('rc = resize_lane_read(kv, ino, gen, lane, coord, ctx, &pend, b, &bl, &before);', 'lane-before'),
                   ('rc = inode_read_tx(kv, ino, coord, ctx, &pend, &row);', 'inode-row'),
                   ('rc = resize_lane_read(kv, ino, gen, lane, coord, ctx, &pend, a, &al, &after);', 'lane-after'),
                   ('rc = efs_meta_get_writer_view_tx(kv, ino, gen, coord, ctx, &again);', 'view-again'),
                   ('rc = efs_txn_pending_recheck(&pend, coord, ctx, &moved);', 'recheck')):
    if site == 'view-first':
        after(lanes, '        ' + call + '\n', '        if (rc != EFS_OK) ' + VT(site) + '\n')
    else:
        sub(lanes, '            ' + call + '\n', '        {\n            ' + call +
            '\n            if (rc != EFS_OK) ' + VT(site) + '\n        }\n')
sub(lanes, '''            row.content_epoch != view.authority_epoch)
            continue;
        if (!bl) {
            if (row.active_lanes & (1ull << lane))
                return EFS_ERR_BUSY;
        } else if (before.fenced_epoch != view.authority_epoch) {
            return EFS_ERR_BUSY;
        }
        *out = view;''', '''            row.content_epoch != view.authority_epoch) {
            ''' + p('moved ino=%llu ci=%u attempt=%u pend=%d lane=%d row_epoch=%llu view_epoch=%llu',
                    U + 'ino', 'ci', 'attempt', 'moved', '(bl != al || memcmp(b, a, bl) != 0)',
                    U + 'row.content_epoch', U + 'view.authority_epoch') + '''
            continue;
        }
        if (!bl) {
            if (row.active_lanes & (1ull << lane)) {
                ''' + p('busy site=lane-absent-active ino=%llu ci=%u lane=%u row_epoch=%llu', U + 'ino', 'ci',
                        '(unsigned)lane', U + 'row.content_epoch') + '''
                return EFS_ERR_BUSY;
            }
        } else if (before.fenced_epoch != view.authority_epoch) {
            ''' + p('busy site=lane-epoch ino=%llu ci=%u lane=%u row_epoch=%llu lane_epoch=%llu sweep_target=%llu '
                    'swept=%llu seq=%llu', U + 'ino', 'ci', '(unsigned)lane', U + 'view.authority_epoch',
                    U + 'before.fenced_epoch', U + 'before.sweep_target', U + 'before.swept_epoch',
                    U + 'before.seq') + '''
            return EFS_ERR_BUSY;
        }
        ''' + p('view-ok ino=%llu ci=%u lane=%u row_epoch=%llu lane_epoch=%llu', U + 'ino', 'ci', '(unsigned)lane',
                U + 'view.authority_epoch', U + '(bl ? before.fenced_epoch : 0)') + '''
        *out = view;''')
sub(lanes, '''        *out = view;
        return EFS_OK;
    }
    return EFS_ERR_BUSY;
}

int efs_meta_lane_value_raises(''', '''        *out = view;
        return EFS_OK;
    }
    ''' + p('busy site=four-moves ino=%llu ci=%u', U + 'ino', 'ci') + '''
    return EFS_ERR_BUSY;
}

int efs_meta_lane_value_raises(''')

lookup = 'src/meta/meta_apply/lookup.c'
sub(lookup, '''        int rc = inode_read_tx(kv, ino, coord, ctx, &pend, &before);
        if (rc != EFS_OK)
            return rc;''', '''        int rc = inode_read_tx(kv, ino, coord, ctx, &pend, &before);
        if (rc != EFS_OK) {
            ''' + p('busy site=inner-inode-first ino=%llu attempt=%u rc=%d', U + 'ino', 'attempt', 'rc') + '''
            return rc;
        }''')
sub(lookup, '''            rc = efs_txn_pending_recheck(&pend, coord, ctx, &moved);
        if (rc != EFS_OK)
            return rc;''', '''            rc = efs_txn_pending_recheck(&pend, coord, ctx, &moved);
        if (rc != EFS_OK) {
            ''' + p('busy site=inner-reads ino=%llu attempt=%u rc=%d', U + 'ino', 'attempt', 'rc') + '''
            return rc;
        }''')
sub(lookup, '''        *out = view;
        return EFS_OK;
    }
    return EFS_ERR_BUSY;
}''', '''        *out = view;
        return EFS_OK;
    }
    ''' + p('busy site=inner-four-moves ino=%llu', U + 'ino') + '''
    return EFS_ERR_BUSY;
}''')

# ---- server: what changes a lane's content epoch
after('src/meta/meta_apply/rows.c', '''    if (epoch <= ln->fenced_epoch)
        return 0;
''', '    ' + p('lane-adopt from=%llu to=%llu', U + 'ln->fenced_epoch', U + 'epoch') + '\n')
before('src/meta/meta_apply/publish.c', '    (void)lane_adopt(&ln, p->content_epoch);\n',
       '    if (p->content_epoch > ln.fenced_epoch || !ln.seq)\n        ' +
       p('lane-set by=publish ino=%llu ci=%u from=%llu to=%llu', U + 'p->ino', 'p->chunk_index',
         U + 'ln.fenced_epoch', U + 'p->content_epoch') + '\n')
before('src/meta/meta_apply/tsweep.c', '    (void)lane_adopt(&ln, target);\n',
       '    ' + p('lane-set by=sweep ino=%llu lane=%u from=%llu to=%llu', U + 'ino', '(unsigned)lane',
                U + 'ln.fenced_epoch', U + 'target') + '\n')
sub(lanes, '''        lane.fenced_epoch = epoch;
        lane.max_end = 0;''', '''        ''' + p('lane-set by=fence ino=%llu to=%llu line=%d', U + 'ino', U + 'epoch', '__LINE__') + '''
        lane.fenced_epoch = epoch;
        lane.max_end = 0;''', count=2)
before(lanes, '        stamp.fenced_epoch = q.view.authority_epoch; ++stamp.seq;\n',
       '        ' + p('lane-set by=bootstrap-prepare ino=%llu lane=%u from=%llu to=%llu', U + 'q.view.ino',
                    '(unsigned)q.lane', U + 'stamp.fenced_epoch', U + 'q.view.authority_epoch') + '\n')
before('src/meta/meta_apply/attr.c', '    ln->fenced_epoch = *(const uint64_t *)arg;\n',
       '    ' + p('lane-set by=attr-fence from=%llu to=%llu', U + 'ln->fenced_epoch',
                U + '*(const uint64_t *)arg') + '\n')
after('src/meta/meta_apply/append.c', '''        history.revision++;
        row.content_epoch++;
''', '        ' + p('shrink ino=%llu epoch=%llu size=%llu', U + 't->ino', U + 'row.content_epoch', U + 't->size') +
    '\n')

# ---- server: the view's answer, the sweep, the REPORT answer
host = 'src/server/raft_host.c'
sub(host, '''            rc = host_read_index(h, groups[i], &hint);
            if (rc == EFS_OK) *covered |= bit;''', '''            rc = host_read_index(h, groups[i], &hint);
            if (rc != EFS_OK) ''' + p('busy site=read-index ino=%llu ci=%u group=%u rc=%d', U + 'req->ino',
                                      'req->chunk_index', '(unsigned)groups[i]', 'rc') + '''
            if (rc == EFS_OK) *covered |= bit;''')
sub(host, '''        if (rc == EFS_OK)
            gen = row.generation;
    }''', '''        if (rc == EFS_OK)
            gen = row.generation;
        else ''' + p('busy site=serve-row ino=%llu ci=%u rc=%d', U + 'req->ino', 'req->chunk_index', 'rc') + '''
    }''')
before(host, '''    out->status = rc_to_inode_status(rc);
    out->primary_id = host_reply_hint(rc, hint);
    if (rc == EFS_OK) {
        out->ino = view.ino;''', '    ' + p('serve ino=%llu ci=%u rc=%d epoch=%llu', U + 'req->ino', 'req->chunk_index',
                                            'rc', U + '(rc == EFS_OK ? view.authority_epoch : 0)') + '\n')
sub(host, '''        trunc_age[slot].first_ns = now;
        return 0;
    }
    return now - trunc_age[slot].first_ns >= TRUNC_SWEEP_MIN_AGE_NS;''', '''        trunc_age[slot].first_ns = now;
        ''' + p('sweep-seen ino=%llu target=%llu', U + 'ino', U + 'target') + '''
        return 0;
    }
    ''' + p('sweep-age ino=%llu target=%llu age_ms=%llu', U + 'ino', U + 'target',
            U + '((now - trunc_age[slot].first_ns) / 1000000ull)') + '''
    return now - trunc_age[slot].first_ns >= TRUNC_SWEEP_MIN_AGE_NS;''')
after(host, '''                int src = host_gc_propose(h, efs_raft_shard_group(efs_kv_lane_shard(c.ino[i], lane)),
                                          cmd, 31 + 16 * hist.count);
''', '                ' + p('sweep-propose ino=%llu lane=%u target=%llu rc=%d', U + 'c.ino[i]', '(unsigned)lane',
                            U + 'target', 'src') + '\n')
before(host, 'void server_raft_host_report(const struct efs_chunk_rec *recs, uint32_t count,\n',
       '''struct vt_report { const struct efs_chunk_rec *recs; uint32_t count; const struct efs_report_pubid *pubid;
                   struct efs_msg_inode_reply *out; };
static void vt_report_done(struct vt_report *v)
{
    ''' + p('report ino=%llu count=%u ci=%u epoch=%llu pub=%llu status=%d phase=%s',
            U + '(v->count ? v->recs[0].ino : 0)', 'v->count', '(v->count ? v->recs[0].chunk_index : 0)',
            U + '(v->count ? v->recs[0].publish_epoch : 0)', U + '(v->pubid ? v->pubid->seq : 0)',
            '(int)v->out->status', 'host_report_note.phase ? host_report_note.phase : "-"') + '''
}

''')
after(host, '''    struct efs_raft_host *h = g_host;
    uint64_t end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;
    uint32_t recovered = UINT32_MAX; /* the shard last handed to the early recovery */
''', '''    __attribute__((cleanup(vt_report_done))) struct vt_report vt = {recs, count, pubid, out};
''')

# ---- keep every run's logs
sub('scripts/evidence/k190/truncate_series.py', 'if bad or any(count[k] for k in JUDGED):', 'if True:')

for name, s in files.items():
    (tree / name).write_text(s)
print('view trace added to', tree, len(files), 'files')
