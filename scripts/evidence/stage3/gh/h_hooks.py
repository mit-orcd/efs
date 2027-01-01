"""Exact private-source H hooks. No files are edited by importing this module."""
import re


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('H hook changed: '+old[:90])
    return text.replace(old, new)


def function(text, name):
    # Mask C comments/strings before balancing; preserve offsets/newlines.
    mask = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
                  lambda m: ''.join('\n' if c=='\n' else ' ' for c in m[0]), text, flags=re.S)
    found = []
    for m in re.finditer(r'(?m)^(?:static )?int '+re.escape(name)+r'\s*\(', mask):
        pos = m.end(); depth = 1
        while depth:
            depth += (mask[pos]=='(')-(mask[pos]==')'); pos += 1
        while mask[pos].isspace(): pos += 1
        if mask[pos] != '{': continue
        body = pos; depth = 1; pos += 1
        while depth:
            depth += (mask[pos]=='{')-(mask[pos]=='}'); pos += 1
        found.append((m.start(), body, pos))
    if len(found)!=1: raise ValueError('H definition missing/ambiguous: '+name)
    return found[0]


def wrap(text, name, arguments, before, after=''):
    a,b,c = function(text,name)
    signature=text[a:b].rstrip()
    impl=signature.replace(name+'(', 'ghh_impl_'+name+'(', 1)
    if impl==signature:
        impl=re.sub(r'\b'+name+r'\s*\(', 'ghh_impl_'+name+'(', signature, count=1)
    wrapper=signature+'\n{\n'+before+'\n    int ghh_rc = ghh_impl_'+name+'('+arguments+');\n'+after+'\n    return ghh_rc;\n}\n'
    return text[:a]+signature+';\n'+impl+'\n'+text[b:c]+'\n'+wrapper+text[c:]


def scope(text,name,args,kind,ino='0',before='',after=''):
    return wrap(text,name,args,
                '    struct ghh_scope ghh_s = ghh_begin('+kind+', '+ino+', 0);\n'+before,
                after+'\n    ghh_end(&ghh_s, ghh_rc);')


def instrument(files):
    result={}
    for path, original in files.items():
        if 'stage3_h.h' in original: raise ValueError('already H instrumented: '+path)
        result[path]='#include "stage3_h.h"\n'+original
    p='src/server/raft_host.c';s=result[p]
    s=wrap(s,'host_propose_impl','h, group, cmd, clen, idx, term, leader_hint, local_only','',
           '    ghh_entry(ghh_rc == EFS_OK && term && !*term ? 12 : 4, group, ghh_rc == EFS_OK && idx ? *idx : 0, ghh_rc == EFS_OK && term ? *term : 0, cmd && clen ? cmd[0] : 0, ghh_rc);')
    s=once(s,'    uint64_t a0 = 0;\n    uint64_t wp0 = write_prof_on() ? wprof_now() : 0;',
           '    ghh_entry(5, g->group, index, term, cmd && clen ? cmd[0] : 0, 0);\n    uint64_t a0 = 0;\n    uint64_t wp0 = write_prof_on() ? wprof_now() : 0;')
    result[p]=s
    p='src/server/handler.c';s=result[p]
    s=once(s,'        /* A member whose host is not running answers every host-backed request',
           '        GHH_AUTO(ghh_request, ghh_receive(conn->fd, type, payload, payload_len));\n        /* A member whose host is not running answers every host-backed request')
    result[p]=s
    p='src/common/protocol.c';s=result[p]
    s=wrap(s,'efs_conn_send_msg_parts','c, type, part1, part1_len, part2, part2_len',
           '    uint64_t ghh_id = c && !c->is_server && type != EFS_MSG_CLIENT_HELLO ? ghh_send(c->fd, type, part1, part1_len, part2, part2_len) : 0;\n    ghh_suppress(1);',
           '    ghh_suppress(-1);\n    ghh_sent(ghh_id, ghh_rc);')
    s=wrap(s,'efs_send_msg_parts','fd, type, part1, part1_len, part2, part2_len',
           '    uint64_t ghh_id = ghh_observe_raw() && type != EFS_MSG_CLIENT_HELLO ? ghh_send(fd,type,part1,part1_len,part2,part2_len) : 0;',
           '    ghh_sent(ghh_id,ghh_rc);')
    for name,args in [('efs_conn_recv_msg','c, type, payload, payload_len'),
                      ('efs_conn_recv_msg_into','c, type, status, hdr, hdr_len, body, body_len'),
                      ('efs_conn_recv_put_reply','c, type, status, path, epoch, ack, full'),
                      ('efs_conn_recv_u8_reply','c, type, status'),
                      ('efs_conn_recv_segment_reply','c, hdr, body, body_cap, owned')]:
        s=wrap(s,name,args,'    uint64_t ghh_id = c && !c->is_server ? ghh_reply_wait(c->fd) : 0;','    ghh_waited(ghh_id, ghh_rc);')
    result[p]=s
    p='src/client/efs_fuse/namespace.c';s=result[p]
    s=scope(s,'efs_fuse_create_at','parent_ino, name, mode, fi, out_ino, created','GHH_CREATE')
    result[p]=s
    p='src/client/efs_fuse/write.c';s=result[p]
    for name,args,kind,ino in [
        ('efs_fuse_write','ino, buf, size, offset, fi','GHH_WRITE','efs_file_ino(fi, 0)'),
        ('efs_fuse_write_buf','ino, buf, offset, fi','GHH_WRITE','efs_file_ino(fi, 0)'),
        ('efs_fuse_fsync_ino','ino, isdatasync, fi','GHH_FSYNC','efs_file_ino(fi, (efs_ino_t)ino)'),
        ('efs_fuse_flush_ino','ino, fi','GHH_FSYNC','efs_file_ino(fi, (efs_ino_t)ino)')]:
        s=scope(s,name,args,kind,ino)
    result[p]=s
    p='src/client/efs_fuse/release.c';s=result[p]
    s=scope(s,'efs_fuse_release_ino','ino, fi','GHH_CLOSE','efs_file_ino(fi, (efs_ino_t)ino)')
    result[p]=s
    p='src/client/inode_rpc.c';s=result[p]
    s=scope(s,'create_request_rpc','r, probe','GHH_CREATE',after='''    if (r && r->complete && r->result == EFS_OK)
        ghh_file(g_client.export_id, r->inode.ino, r->generation,
                 r->wire.q.id.client_uuid, r->wire.q.id.session_epoch, r->wire.q.id.seq);''')
    s=scope(s,'rpc_put_ticket','ticket, n, probe_only, state',
            '(probe_only == 2 || probe_only == 4) ? GHH_SETTLE : probe_only == 1 ? GHH_STATUS : GHH_ADMIT',
            before='''    uint64_t ghh_ids[EFS_PUT_TICKET_SETTLE_MAX] = {0};
    if (ticket && n <= EFS_PUT_TICKET_SETTLE_MAX)
        for (uint32_t ghh_i=0; ghh_i<n; ++ghh_i)
            ghh_ids[ghh_i] = ghh_file(g_client.export_id, ticket[ghh_i].ino, ticket[ghh_i].inode_gen,
                     ticket[ghh_i].id.client_uuid, ticket[ghh_i].id.session_epoch, ticket[ghh_i].id.seq);''',
            after='''    if (ticket && n <= EFS_PUT_TICKET_SETTLE_MAX && probe_only != 1)
        for (uint32_t ghh_i=0; ghh_i<n; ++ghh_i) {
            int ghh_ok = ghh_rc == EFS_OK && state &&
                (probe_only == 0 ? *state == EFS_PUT_TICKET_ADMITTED :
                 probe_only == 2 ? ghh_i < *state : ((*state >> ghh_i) & 1u));
            ghh_outcome(ghh_ids[ghh_i], (probe_only == 2 || probe_only == 4) ? GHH_SETTLE : GHH_ADMIT, ghh_ok, ghh_rc);
        }''')
    report_before = '    uint64_t ghh_ids[256] = {0};\n    if (count > 256 || ino_count > 256) ghh_entry(99,0,0,0,0,0);\n    if (recs && count <= 256)\n        for (uint32_t i=0;i<count;i++) ghh_ids[i]=ghh_file(export_id,recs[i].ino,recs[i].file_generation,NULL,0,recs[i].put_seq);\n    if (irecs && ino_count <= 256)\n        for (uint32_t i=0;i<ino_count;i++) ghh_file(export_id,irecs[i].ino,0,NULL,0,0);'
    report_after = '    if (recs && count <= 256)\n        for (uint32_t i=0;i<count;i++) ghh_outcome(ghh_ids[i],GHH_PUBLISH,ghh_rc==EFS_OK,ghh_rc);'
    for name,args in [('efs_client_rpc_report_dirty_pub','export_id, recs, count, irecs, ino_count, sync, pubid'),
                      ('efs_client_rpc_report_resolve','export_id, recs, count, irecs, ino_count, sync, pubid, sent, rc, ino')]:
        s=scope(s,name,args,'GHH_PUBLISH',before=report_before,after=report_after)
    result[p]=s
    p='src/client/write.c';s=result[p]
    s=scope(s,'dcache_put_now_budgeted','ino, ci, chunk, chunk_size, base_gen, snap_seq, snap_end, delta_off, delta_len, obs, park','GHH_PUT','ino')
    s=scope(s,'report_dirty_ino_run','only_ino, sync, completion_deadline, resolved_stale, applied','sync ? GHH_PUBLISH : GHH_BACKGROUND_PUBLISH','only_ino')
    s=once(s,'struct pub_slot {','struct pub_slot {\n    uint64_t ghh_owner;')
    s=once(s,'        pub_slots[i].used = 1;','        pub_slots[i].used = 1;\n        pub_slots[i].ghh_owner = ghh_current();')
    # The REPORT's two publication waits; a writer's (report == 0) is not observed.
    s=once(s,'static int pub_get_locked(efs_ino_t ino, int report, uint64_t end_ms)',
           '''/* dirty_mu protects the exact publisher whose release we await. */
static uint64_t ghh_pub_wait(efs_ino_t ino)
{
    unsigned ghh_owners=0;
    for (int ghh_i=0;ghh_i<PUB_SLOTS;ghh_i++) {
        struct pub_slot *ghh_slot=&pub_slots[ghh_i];
        if (!ghh_slot->used) continue;
        if (!ino || pub_slot_holds(ghh_i,ino) || pub_full_locked()) {
            if (ghh_slot->ghh_owner) { ghh_depends_on(ghh_slot->ghh_owner); ghh_owners++; }
            else ghh_entry(99,0,0,0,0,0);
        }
    }
    if (!ghh_owners) ghh_entry(99,0,0,0,0,0); /* behind a queued caller only */
    return ghh_wait(3,ghh_current());
}

static int pub_get_locked(efs_ino_t ino, int report, uint64_t end_ms)''')
    s=once(s,'''            if (efs_line_wait(&pub_room, &g_client.dirty_mu, pub_has_room,
                              NULL, end_ms) != EFS_OK)
                break;''','''            uint64_t ghh_wait_id=report?ghh_pub_wait(ino):0;
            int ghh_wait_rc=efs_line_wait(&pub_room, &g_client.dirty_mu, pub_has_room,
                                          NULL, end_ms);
            ghh_waited(ghh_wait_id,ghh_wait_rc);
            if (ghh_wait_rc != EFS_OK)
                break;''')
    s=once(s,'''        if (efs_wait_cond(&w, &pub_cv, &g_client.dirty_mu, &holders,
                          end_ms) != EFS_OK)
            break;''','''        uint64_t ghh_wait_id=report?ghh_pub_wait(ino):0;
        int ghh_wait_rc=efs_wait_cond(&w, &pub_cv, &g_client.dirty_mu, &holders,
                                      end_ms);
        ghh_waited(ghh_wait_id,ghh_wait_rc);
        if (ghh_wait_rc != EFS_OK)
            break;''')
    s=scope(s,'efs_client_put_fragments_parallel','ino, chunk_index, nodes, fragments, frag_len, checksums, delta_off, delta_len, ticket','GHH_PUT','ino',
            after='''    if (ticket && ticket->ino && ticket->inode_gen) {
        uint64_t ghh_id=ghh_file(g_client.export_id,ticket->ino,ticket->inode_gen,ticket->id.client_uuid,ticket->id.session_epoch,ticket->id.seq);
        ghh_outcome(ghh_id,GHH_PUT,ghh_rc==EFS_OK,ghh_rc);
    }''')
    s=scope(s,'put_pool_run','jobs, batch','GHH_ENQUEUE',before='''    if (jobs && batch <= EFS_WRITE_PIPELINE)
        for (uint32_t i=0;i<batch;i++) jobs[i].ghh_origin=ghh_current();
    else if (batch) ghh_entry(99,0,0,0,0,0);''')
    s=once(s,'struct chunk_put_job {','struct chunk_put_job {\n    uint64_t ghh_origin;')
    s=once(s,'    struct chunk_put_job *job = arg;',
           '    struct chunk_put_job *job = arg;\n    GHH_AUTO(ghh_job, ghh_begin(GHH_JOB, job->ino, job->ghh_origin));\n    ghh_job.result = &job->rc;')
    s=once(s,'        pthread_cond_wait(&bp.cv, &bp.mu);','        ghh_cond_wait(&bp.cv, &bp.mu, ghh_current());')
    result[p]=s
    p='src/client/efs_fuse/writeback.c';s=result[p]
    s=scope(s,'efs_wb_enqueue_owned','ino, offset, size, copy, free_base, buf_cap','GHH_ENQUEUE','ino')
    s=once(s,'struct efs_wb_job {','struct efs_wb_job {\n    uint64_t ghh_origin; /* private observation edge only */')
    s=once(s,'    g_wb.q[g_wb.tail].deadline = outer ?', '    g_wb.q[g_wb.tail].ghh_origin = ghh_current();\n    g_wb.q[g_wb.tail].deadline = outer ?')
    s=once(s,'        struct efs_wb_job job = g_wb.q[g_wb.head];',
           '        struct efs_wb_job job = g_wb.q[g_wb.head];\n        GHH_AUTO(ghh_job, ghh_begin(GHH_JOB, job.ino, job.ghh_origin));')
    s=once(s,'        pthread_cond_wait(&done_cv, &g_wb.mu);','        ghh_cond_wait(&done_cv, &g_wb.mu, ghh_current());')
    # End before signalling completion; cleanup then becomes a no-op.
    s=once(s,'        if (job.done) {','        ghh_end(&ghh_job, rc);\n        if (job.done) {')
    result[p]=s
    p='src/client/put_ticket_owner.c';s=result[p]
    s=scope(s,'efs_client_put_admit','ino, ci, nodes, checksums, frag_len, delta_off, delta_len, out','GHH_ADMIT','ino')
    s=once(s,'    int taken, done, admitted;','    int taken, done, admitted;\n    uint64_t ghh_origin;')
    s=once(s,'    if (!g_admit.tail[g]) g_admit.tail[g] = &g_admit.head[g];',
           '    me->ghh_origin = ghh_current();\n    if (!g_admit.tail[g]) g_admit.tail[g] = &g_admit.head[g];')
    # In a wait scope a queued ticket waits on the sender here instead.
    s=once(s,'            int rc = efs_wait_cond(&wait, &g_admit.answered, &g_admit.mu, &sender, 0);',
           '''            uint64_t ghh_wait_id=ghh_wait(2,ghh_current());
            int rc = efs_wait_cond(&wait, &g_admit.answered, &g_admit.mu, &sender, 0);
            ghh_waited(ghh_wait_id,rc);''')
    s=once(s,'            pthread_cond_wait(&g_admit.cv, &g_admit.mu);',
           '            ghh_cond_wait(&g_admit.cv, &g_admit.mu, ghh_current());')
    s=once(s,'        rc = efs_client_rpc_put_ticket_batch(batch, used, 0, &mask);',
           '''        struct ghh_scope ghh_batch=ghh_begin(GHH_ADMIT,0,0);
        for (uint32_t i=0;i<n;i++) if (position[i]>=0) ghh_dependency(take[i]->ghh_origin);
        rc = efs_client_rpc_put_ticket_batch(batch, used, 0, &mask);
        ghh_end(&ghh_batch,rc);''')
    result[p]=s
    return result


PATHS=('src/server/raft_host.c','src/server/handler.c','src/common/protocol.c',
       'src/client/efs_fuse/namespace.c','src/client/efs_fuse/write.c',
       'src/client/efs_fuse/release.c','src/client/inode_rpc.c','src/client/write.c',
       'src/client/efs_fuse/writeback.c','src/client/put_ticket_owner.c')
