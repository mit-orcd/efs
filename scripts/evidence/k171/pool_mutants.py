#!/usr/bin/env python3
"""K171: each mutant of a client pool's use of progress.h (writeback queue, PUT
shard, put tickets, publication slots, REPORT record budget, buffer admission,
the PUT's retries and its stamps, the REPORT's wait, a drain of one inode's
writeback jobs, the PUT windows, the ticket batch, the wait scope of the four
data entries) must fail the test named with it.

Each runs on a copy of src/, include/, deps/ and tests/, in its own process group under
a time limit. A mutant is killed by an assertion, a contract abort, a crash or a hang; a
build error counts as survived.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import signal
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
LIMIT_S = 60
WB, PUT = 'src/client/efs_fuse/writeback.c', 'src/client/write.c'
WORKER, QUEUE, SHARD = 'test_wb_worker_budget', 'test_write_queue', 'test_put_pool_budget'
OWNER, TICKET, RPC = 'src/client/put_ticket_owner.c', 'test_k171_ticket_wait', 'test_put_ticket_rpc'
COMPACT = 'test_put_ticket_compact'
SLOTS, SNAP, LOOP = 'test_k171_report_wait', 'test_report_snapshot_locks', 'test_k122_report_loop'
COUNT, PRESS = 'test_k171_reclaim_count', 'test_report_pressure'
ADMITA, MEMORY = 'test_pressure_admission', 'test_client_memory'
BUFS, BUF, ADMIT, ADMITW = 'src/client/bufpool.c', 'test_k171_buffer_admission', 'src/client/efs_fuse/write.c', 'test_pressure_wait_budget'
SCRATCH = 'test_k170_drain_scratch'
APPEND, STAGE = 'src/client/efs_fuse/append.c', 'test_append_stage_order'
IDENT, RESERVE = 'test_k171_append_identity', 'test_append_reserve_budget'
RETRY, REPLY = 'test_put_retry_budget', 'test_put_reply_deadline'
HELD = 'test_k171_held_unit_deadline'
DRAIN = 'test_wb_drain_budget'
OPEN, HANDOFF = 'src/client/efs_fuse/open.c', 'test_k171_append_handoff'
TURN = 'src/client/inode_rpc.c'
PREPARED, BATCH = 'test_append_prepared', 'test_meta_flush_batch'
DC, PROOF, CUT = 'src/client/data_commit.c', 'test_k171_commit_wait', 'test_k106_commit_cut'
LOOKUP = 'test_w155_report_resolve'
PW, WIN, CALLERS = 'src/client/put_window.c', 'test_put_window_deadline', 'test_put_window_callers'
NODES, CHECKOUT = 'src/client/node_cache.c', 'test_conn_checkout_budget'

MUTANTS = {
    'writeback: a popped job is not followed': (
        WB, 'efs_line_busy(&g_wb.room, (unsigned)wid, job.rec);', '', WORKER),
    'writeback: the worker does not join its job': (
        WB, 'efs_wait_scope_join(&joined, job.rec, job.absolute_ms);',
        'efs_wait_scope_join(&joined, NULL, 0);', WORKER),
    'writeback: a pop wakes nobody': (
        WB, 'job.rec);\n        efs_line_wake(&g_wb.room);', 'job.rec);', WORKER),
    'writeback: a job carries no record': (
        WB, 'g_wb.q[g_wb.tail].rec = efs_wait_record();', 'g_wb.q[g_wb.tail].rec = NULL;', QUEUE),
    'writeback: a queued job renews nobody': (
        WB, 'efs_line_served(&g_wb.room);', '', QUEUE),
    'writeback: a stop wakes nobody': (
        WB, 'efs_line_wake(&g_wb.room); /* each', '/* each', QUEUE),
    'PUT: a popped job is not followed': (
        PUT, 'efs_line_busy(&g_put_sh[si].room, 0, job->rec);', '', SHARD),
    'PUT: the worker does not join its job': (
        PUT, 'efs_wait_scope_join(&joined, job->rec, job->absolute_ms);',
        'efs_wait_scope_join(&joined, NULL, 0);', SHARD),
    'PUT: a pop wakes nobody': (
        PUT, 'job->rec);\n        efs_line_wake(&g_put_sh[si].room);', 'job->rec);', SHARD),
    'PUT: a job carries no record': (
        PUT, 'jobs[i].rec = efs_wait_record();', 'jobs[i].rec = NULL;', SHARD),
    'PUT: the worker drops the end of its job': (
        PUT, 'job->rec, job->absolute_ms);', 'job->rec, 0);', SHARD),
    'PUT: a job carries no end': (
        PUT, 'jobs[i].absolute_ms = scope ? scope->absolute_ms : 0;', 'jobs[i].absolute_ms = 0;', SHARD),
    'PUT: a batch in a scope still gets 30 s': (
        PUT, 'previous || scope ? previous', 'previous ? previous', SHARD),
    'PUT: in a scope a BUSY third member uses up the attempts': (
        PUT, '                counted -= scoped;\n', '', RETRY),
    'PUT: in a scope a BUSY reply uses up the attempts': (
        PUT, '\n            counted -= scoped;', '', RETRY),
    'PUT: without a scope a BUSY reply does not count': (
        PUT, '\n            counted -= scoped;', '\n            counted--;', RETRY),
    'PUT: a BUSY third member never ends it': (
        PUT, ' || (scoped && own_wait_expired(own))', '', RETRY),
    'PUT: a BUSY reply never ends it': (
        PUT, '            if (scoped && own_wait_expired(own))\n                return rc;\n', '', RETRY),
    'PUT: an acknowledgement renews nothing': (
        PUT, 'efs_wait_moved(own, efs_wait_now_ms());', '(void)own;', RETRY),
    'PUT: every attempt renews it': (
        PUT, 'if (acked[0] + acked[1] + acked[2] > had)', 'if (had >= 0)', RETRY),
    'PUT: the events of its operation renew it': (
        PUT, 'efs_wait_until(own, NULL);', 'efs_wait_until(own, efs_wait_record());', RETRY),
    'PUT: a scope still gets the 30 s default': (
        PUT, 'if (!previous && !efs_wait_current())', 'if (!previous)', RETRY),
    'PUT: no default without a scope': (
        PUT, 'if (!previous && !efs_wait_current())', 'if (0)', RETRY),
    'stamp: an acknowledgement stamps nothing': (
        PUT, 'efs_wait_event(); /* a new acknowledgement', '/* a new acknowledgement', REPLY),
    'stamp: a BUSY reply': (
        PUT, 'if (status == EFS_PUT_CHUNK_BUSY) {\n',
        'if (status == EFS_PUT_CHUNK_BUSY) {\n        efs_wait_event();\n', REPLY),
    'stamp: a quota reply': (
        PUT, 'if (status == EFS_PUT_CHUNK_QUOTA_EXCEEDED) {\n',
        'if (status == EFS_PUT_CHUNK_QUOTA_EXCEEDED) {\n        efs_wait_event();\n', REPLY),
    'stamp: a stale reply': (
        PUT, 'if (status == EFS_PUT_CHUNK_STALE) {\n',
        'if (status == EFS_PUT_CHUNK_STALE) {\n        efs_wait_event();\n', REPLY),
    'stamp: a carried acknowledgement': (
        PUT, 'if (acked_out && acked_out[i]) {\n            acks++;\n',
        'if (acked_out && acked_out[i]) {\n            efs_wait_event();\n            acks++;\n', REPLY),
    'a refused step of the caller\'s own job holds it': (
        'src/client/progress.c', 'if (v.end && !source->of_self)', 'if (v.end)', SHARD),
    'PUT: a queued job renews nobody': (
        PUT, 'efs_line_served(&g_put_sh[si].room);', '', SHARD),
    'ledger: a retired slot is found': (
        OWNER, 'g_ledger.e[at].ticket.id.seq == seq && !g_ledger.e[at].gone', 'g_ledger.e[at].ticket.id.seq == seq', COMPACT),
    'ledger: a walk returns a retired slot': (
        OWNER, 'while (at < g_ledger.end && g_ledger.e[at].gone) at++;', '', COMPACT),
    'ledger: a walk repeats its ticket': (
        OWNER, 'ledger_slot_of(seq + 1)', 'ledger_slot_of(seq)', COMPACT),
    'ledger: a retired ticket stays indexed': (
        OWNER, '*at = e->same_next;', '', COMPACT),
    'ledger: compaction keeps retired slots': (
        OWNER, 'if (!g_ledger.e[i].gone) g_ledger.e[out++]', 'g_ledger.e[out++]', COMPACT),
    'ledger: compaction leaves the head behind': (
        OWNER, 'g_ledger.head = 0;\n        g_ledger.end = out;', 'g_ledger.end = out;', COMPACT),
    'ledger: retiring follows a broken link': (OWNER, 'if (!link) return 0;', '', COMPACT),
    'ledger: a refused retirement closes its stripe': (
        OWNER, 'if (!gone || !ledger_remove(gone)) continue;',
        'if (!gone) continue;\n        ledger_remove(gone);', COMPACT),
    'ledger: a completion follows a broken link': (
        OWNER, 'ledger_linked(seq);\n        if (!e) break;', 'ledger_linked(seq);', COMPACT),
    'ledger: a broken link reads as absent': (
        OWNER, 'return EFS_ERR_PROTO; /* no verdict', 'return EFS_ERR_NOT_FOUND; /* no verdict', COMPACT),
    'ledger: a broken link is said every time': (
        OWNER, 'if (!__atomic_exchange_n(&said, 1, __ATOMIC_ACQ_REL))', 'if ((void)said, 1)', COMPACT),
    'ledger: a fault build goes on past a broken link': (
        OWNER, '#if EFS_FAULTS\n        abort();\n#endif\n', '', COMPACT),
    'ledger: a settle wakes nobody': (
        OWNER, 'if (freed) efs_line_wake(&g_ledger.room);', '(void)freed;', TICKET),
    'ledger: a never-sent release wakes nobody': (
        OWNER, 'if (ledger_remove(e)) efs_line_wake(&g_ledger.room);', '(void)ledger_remove(e);', TICKET),
    'ledger: a finished PUT asks for no settle': (
        OWNER, 'if (kick) efs_client_put_settle_kick();\n}\n\nvoid efs_client_put_done', '(void)kick;\n}\n\nvoid efs_client_put_done', TICKET),
    'ledger: a taken slot renews nobody': (
        OWNER, 'efs_line_served(&g_ledger.room);', '', TICKET),
    'ledger: a newcomer takes a slot past the head': (
        OWNER, 'if (g_ledger.n >= LEDGER_MAX || g_ledger.room.head) {', 'if (g_ledger.n >= LEDGER_MAX) {', TICKET),
    'ledger: the second cuts a thread deadline': (
        OWNER, 'efs_wait_current() || efs_client_rpc_deadline_ms()', 'efs_wait_current()', TICKET),
    'stream: waits right after listing': (
        OWNER, 'enlisted = 1;\n            efs_client_put_settle_kick();',
        'enlisted = 1;\n            efs_client_put_settle_kick();\n            if (stream_wait(&full, &wait, wait_end) != EFS_OK) break;', TICKET),
    'stream: any stream renews': (
        OWNER, 'if (s->shard == ticket_shard(&t[j]) && t[j].id.seq < s->seq)', 'if (t[j].id.seq < s->seq)', TICKET),
    'stream: a newer ticket renews': (
        OWNER, ' && t[j].id.seq < s->seq)', ')', TICKET),
    'stream: a retirement wakes nobody': (
        OWNER, 'if (renewed) efs_cv_broadcast(&g_ledger.retired);', '(void)renewed;', TICKET),
    'stream: a retirement does not renew': (
        OWNER, 'efs_wait_moved(w, me->retired_ms);', '', TICKET),
    'stream: every refusal pauses': (
        OWNER, 'if (!efs_client_put_stream_full(out)) {', 'if (1) {', TICKET),
    'RPC: a full stream is asked again here': (
        'src/client/inode_rpc.c', 'if(reply.rc==EFS_ERR_BUSY && !probe_only && efs_client_put_stream_full(ticket))',
        'if(0 && efs_client_put_stream_full(ticket))', RPC),
    'admission: a new low renews the head alone': (
        BUFS, 'for (struct efs_buf_pressure_waiter *q = w; q; q = q->next)\n                q->moved_ms = now;',
        'w->moved_ms = now;', BUF),
    'batch: a sender without a scope is not followed': (
        OWNER, 'const int unscoped = !efs_wait_current();', 'const int unscoped = 0;', TICKET),
    'admission: a newcomer reserves past the head': (
        BUFS, '(!head || head == t_pressure_waiter) && ', '((void)head, 1) && ', BUF),
    'admission: a prefetch takes the head\'s room': (
        BUFS, '(speculative && pressure_head_locked())', '(speculative && 0 && pressure_head_locked())', BUF),
    'admission: a request that never fits holds the line': (
        BUFS, 'w->need_set && w->bytes <= g_hard && w->metadata <= (8ull << 20)', 'w->need_set', BUF),
    'admission: the queue is a stack': (
        BUFS, 'while (*last) last = &(*last)->next;\n    *last = w;',
        'w->next = *last;\n    *last = w;', BUF),
    'admission: a head that leaves wakes nobody': (
        BUFS, 'if (was_head && head) {', 'if (0 && was_head && head) {', BUF),
    'admission: a reservation renews nobody behind': (
        BUFS, 'w->moved_ms = now;', '(void)now;', BUF),
    'admission: a new low renews nothing': (
        BUFS, 'q->moved_ms = now;\n        }\n        w->best', '(void)now;\n        }\n        w->best', BUF),
    'admission: any shortfall renews': (
        BUFS, 'if (shortfall < w->best) {', 'if (shortfall <= w->best + (g_hard << 1)) {', BUF),
    'admission: becoming head renews': (
        BUFS, 'if (w->best != UINT64_MAX)', 'if (1)', BUF),
    'admission: a wait takes no movement': (
        BUFS, 'efs_wait_moved(&w->wait, w->moved_ms);', '(void)0;', BUF),
    'admission: notifications carry a wait past its bound': (
        BUFS, 'if (efs_wait_current()) {\n            uint64_t until', 'if (0 && efs_wait_current()) {\n            uint64_t until', BUF),
    'admission: an expired wait ignores the room': (
        BUFS, 'if (pressure_head_locked() != w || !room_for_locked(w->bytes, w->metadata))\n                    rc', 'rc', BUF),
    'admission: a queued writer takes room at its expiry': (
        BUFS, 'pressure_head_locked() != w || !room_for_locked', '!room_for_locked', BUF),
    'admission: a notification alone carries a wait past its bound': (
        BUFS, 'if (pressure_head_locked() != w || !room_for_locked(w->bytes, w->metadata))\n                    rc',
        'if (!w->changed)\n                    rc', BUF),
    'K171: step 3: admission: a returned body is no progress': (
        BUFS, '        r->moved_ms = now;\n    pressure_changed_locked(1);', '        (void)now;\n    pressure_changed_locked(1);', BUF),
    'K171: step 3: admission: only the head learns of a returned body': (
        BUFS, 'for (struct efs_buf_pressure_waiter *r = pressure_head_locked(); r; r = r->next)\n        r->moved_ms = now;',
        'if (pressure_head_locked()) pressure_head_locked()->moved_ms = now;', BUF),
    'K171: step 3: admission: a return keeps a request that never fits': (
        BUFS, '*r = pressure_head_locked(); r; r = r->next)', '*r = g_pressure_waiters; r; r = r->next)', BUF),
    'K171: step 3: admission: every completed PUT renews the queue': (
        'src/client/write.c', '    efs_buf_free(*copy, len);\n    *copy = NULL;\n    dcache_snapshot_done(',
        '    efs_buf_free(*copy, len);\n    *copy = NULL;\n    if (job->rc == EFS_OK)\n        efs_buf_pressure_renew();\n    dcache_snapshot_done(', MEMORY),
    'K171: step 3: series: the receipt lookup gets a wait of its own': (
        'src/client/write.c', 'efs_client_rpc_set_deadline_ms(applied ? efs_wait_until(applied, NULL) : completion_deadline);',
        'efs_client_rpc_set_deadline_ms(completion_deadline);', LOOP),
    'K171: step 3: admission: a commit that returns a body renews nobody': (
        'src/client/write.c', '    if (returned)\n        efs_buf_pressure_renew();\n    else if (hit)', '    if (hit)', MEMORY),
    'K171: step 3: admission: a commit that returns no body renews the queue': (
        'src/client/write.c', '    if (returned)\n        efs_buf_pressure_renew();\n    else if (hit)\n        efs_buf_pressure_progress();',
        '    if (hit)\n        efs_buf_pressure_renew();', MEMORY),
    'K171: step 3: setattr: each resend has its own wait only': (
        'src/client/inode_rpc.c', 't < 8 && !efs_wait_over(&w); t++', 't < 8 && !efs_client_rpc_past_deadline(); t++',
        'test_k171_setattr_wait'),
    'K171: step 3: setattr: the resends share one total, progress or not': (
        'src/client/inode_rpc.c', 't < 8 && !efs_wait_over(&w); t++',
        't < 8 && !efs_client_rpc_past_deadline() && (!efs_wait_current() || efs_wait_current()->follow_only ||'
        ' efs_wait_now_ms() < w.since_ms + EFS_WAIT_B_MS); t++', 'test_k171_setattr_wait'),
    'K171: step 3: upload: no PUT of a body renews the queue': (
        'src/client/write.c', '    e->room_noted = 1;\n    return first;', '    e->room_noted = 1;\n    (void)first;\n    return 0;', BUF),
    'K171: step 3: upload: every PUT renews the queue': (
        'src/client/write.c', 'int first = !e->room_noted;', 'int first = 1;', BUF),
    'K171: step 3: upload: the PUT path tells the pool nothing': (
        'src/client/write.c', '            efs_buf_pressure_renew(); /* K171/D64', '            (void)0; /* K171/D64', 'test_fold_observation'),
    'K171: step 3: upload: a new body keeps the old mark': (
        'src/client/write.c', '    if (!e->data)\n        e->room_noted = 0;', '    if (0)\n        e->room_noted = 0;', MEMORY),
    'K171: step 3: upload: a replaced body renews again': (
        'src/client/write.c', '    if (!e->data)\n        e->room_noted = 0;', '    e->room_noted = 0;', MEMORY),
    'K171: step 3: series: a queue wait leaves no stall': (
        'src/client/progress.c', '    ms_raise(&rec->stalled_ms, advanced_at(rec, w->from_ms));', '    (void)rec;\n    (void)w;', 'test_k171_progress'),
    'K171: step 3: series: a wait starts at now, stalled or not': (
        'src/client/progress.c', '            w->from_ms = stalled;', '            (void)stalled;', 'test_k171_progress'),
    'K171: step 3: series: a stall outlives the next advance': (
        'src/client/progress.c', 'if (stalled && advanced_at(t_scope->rec, stalled) == stalled)', 'if (stalled)', 'test_k171_progress'),
    'K171: step 3: series: room that came nearer is no advance': (
        BUFS, '        efs_wait_operation_moved(w->moved_ms); /* room came nearer */\n', '', BUF),
    'K171: step 3: series: the room wait leaves no stall': (
        BUFS, '    efs_wait_operation_stalled(&w->wait);\n    pthread_mutex_unlock', '    pthread_mutex_unlock', BUF),
    'K171: step 3: series: an admission drain gets a whole new B': (
        BUFS, '    efs_wait_operation_stalled(&w->wait); /* asked before a drain: it shares this B */\n', '', BUF),
    'K171: step 3: series: a cut drain is a storage error': (
        ADMIT, 'if (rc == EFS_ERR_NET && !efs_client_rpc_past_deadline() && efs_buf_pressure_overdue())', 'if (0)', ADMITW),
    'admission: a scoped drain BUSY fails the write': (
        ADMIT, 'if (rc == EFS_ERR_BUSY && efs_wait_current())', 'if (0 && rc == EFS_ERR_BUSY && efs_wait_current())', ADMITW),
    'admission: a scoped drain BUSY leaves the scratch wait armed': (
        ADMIT, 'efs_wait_current()) {\n                efs_buf_pressure_scratch(efs_dcache_puts_done() != done);',
        'efs_wait_current()) {', SCRATCH),
    'append: a refused slot is retried': (
        APPEND, 'if (rc != EFS_OK) break;\n            }\n            /* K191',
        'if (rc != EFS_OK) continue;\n            }\n            /* K191', STAGE),
    'identity: taken before the publication wait': (
        APPEND, 'rc=append_publication_wait(ino,&held,&id);',
        'if (slot < 0) slot = efs_client_append_try_begin(&q);\n            rc=append_publication_wait(ino,&held,&id);', IDENT),
    'identity: a sent one kept through the publication wait': (APPEND, 'append_release_sent(ino,id);', '(void)id;', IDENT),
    'identity: a sent one kept through the writers\' wait': (
        APPEND, 'append_release_sent(ino, &id);\n                    rc', 'rc', IDENT),
    'identity: an applied one is freed': (APPEND, 'id->q, 1) != 1)', 'id->q, 1) == 0)', IDENT),
    'identity: freed by the plain abandon': (APPEND, 'id->q, 1) != 1)', 'id->q, 0) != 1)', IDENT),
    'identity: a freed one still counts as sent': (APPEND, '    *id->sent = 0;\n', '', STAGE),
    'append: a late end forgets the foreign refusal': (
        APPEND, 'rc=append_publication_wait(ino,&held,&id);', 'foreign = 0;\n            rc=append_publication_wait(ino,&held,&id);', IDENT),
    'append: a foreign refusal outlives a later answer': (
        APPEND, '            foreign = 0; /* K129: only', '            /* K129: only', RESERVE),
    'append: a foreign refusal outlives a clear probe': (
        APPEND, '                must_probe = 0;\n                foreign = 0;\n', '                must_probe = 0;\n', RESERVE),
    'identity: taken before the stage queue': (
        APPEND, 'rc = efs_client_append_stage_enter(stage);',
        'if (slot < 0) slot = efs_client_append_try_begin(&q);\n                rc = efs_client_append_stage_enter(stage);', IDENT),
    'identity: taken before the writers\' wait': (
        APPEND, 'rc = efs_client_unit_wait_writers(ino);',
        'if (slot < 0) slot = efs_client_append_try_begin(&q);\n                    rc = efs_client_unit_wait_writers(ino);', IDENT),
    'identity: taken before the stripe is retaken': (
        APPEND, 'rc = append_lock(ino, "append");\n                    if (rc != EFS_OK) break;',
        'if (slot < 0) slot = efs_client_append_try_begin(&q);\n                    rc = append_lock(ino, "append");\n                    if (rc != EFS_OK) break;', IDENT),
    'identity: a sent one is given up for a wait': (
        APPEND, 'rc = efs_client_unit_wait_writers(ino);',
        'if (slot >= 0) { efs_client_append_end(slot); slot = -1; sent = 0; }\n                    rc = efs_client_unit_wait_writers(ino);', IDENT),
    'identity: the probe keeps it': (
        APPEND, 'efs_client_append_end(slot); slot = -1;\n                if (pr ==', 'if (pr ==', RESERVE),
    'identity: the stage is kept through the sleep': (
        APPEND, '    if (stage) efs_client_append_stage_leave(stage);\n    efs_buf_pressure_unlock(append_mu(ino));\n    *held = 0;\n',
        '    (void)stage;\n    efs_buf_pressure_unlock(append_mu(ino));\n    *held = 0;\n', IDENT),
    'identity: the stripe is kept through the sleep': (
        APPEND, '    efs_buf_pressure_unlock(append_mu(ino));\n    *held = 0;\n    if (slot == -2)',
        '    if (slot == -2)', IDENT),
    'identity: any sleeper leaves': (
        TURN, 'if (opid_turns == me && ', 'if (', IDENT),
    'identity: no notify after a take': (
        APPEND, 'if (turn->order) { turn->order = 0; efs_client_opid_notify(); }', 'turn->order = 0;', IDENT),
    'identity: the newest sleeper first': (
        TURN, '(*at)->order < me->order', '(*at)->order > me->order', IDENT),
    'identity: several leave on one change': (
        TURN, 'g_client.opid_changes != opid_turn_used && ', '', IDENT),
    'identity: leaves without room': (
        TURN, ' && opid_room_locked()) {', ') {', IDENT),
    'identity: the reply window is ignored': (
        TURN, 'return room && (!low || g_client.opid_next - low < EFS_OPID_REPLY_CACHE);', 'return room;', IDENT),
    'identity: an end wakes no turn sleeper': (
        TURN, 'pthread_cond_broadcast(&opid_turn_cv);\n    /* The space', '/* The space', IDENT),
    'identity: a notify wakes no turn sleeper': (
        TURN, 'pthread_cond_broadcast(&opid_turn_cv);\n    pthread_mutex_unlock(&opid_mu);\n}',
        'pthread_mutex_unlock(&opid_mu);\n}', IDENT),
    'identity: turn sleepers on the realtime clock': (
        TURN, 'pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) ||\n        pthread_cond_init(&opid_turn_cv',
        'pthread_cond_init(&opid_turn_cv', IDENT),
    'identity: the identity sleeps on the realtime condition': (TURN, ' || pthread_cond_init(&opid_cv, &attr))', ')', IDENT),
    'identity: an admission wait on the wall clock': (
        TURN, 'clock_gettime(CLOCK_MONOTONIC, &until);\n    until.tv_nsec += (long)max_ms * 1000000;\n    until.tv_sec += until.tv_nsec / 1000000000;\n    until.tv_nsec %= 1000000000;\n    pthread_mutex_lock(&opid_mu);\n    pthread_cond_timedwait',
        'clock_gettime(CLOCK_REALTIME, &until);\n    until.tv_nsec += (long)max_ms * 1000000;\n    until.tv_sec += until.tv_nsec / 1000000000;\n    until.tv_nsec %= 1000000000;\n    pthread_mutex_lock(&opid_mu);\n    pthread_cond_timedwait', IDENT),
    'identity: a sleeper that gives up says nothing': (
        APPEND, 'if (turn.order) efs_client_opid_notify();', '(void)turn;', IDENT),
    'identity: a sleep costs an attempt': (
        APPEND, '''if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); attempt--; continue; } /* K171: slept for an identity, no round */
                if (slot < 0) { rc = EFS_ERR_BUSY; break; }
            }
            if (!file)''', '''if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); continue; }
                if (slot < 0) { rc = EFS_ERR_BUSY; break; }
            }
            if (!file)''', IDENT),
    'identity: a sleep before the probe costs an attempt': (
        APPEND, '''if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); attempt--; continue; } /* K171: slept for an identity, no round */
                if (slot < 0) { rc = EFS_ERR_BUSY; break; }
                efs_client_rpc_set_deadline_ms(end);
                int pr''', '''if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); continue; }
                if (slot < 0) { rc = EFS_ERR_BUSY; break; }
                efs_client_rpc_set_deadline_ms(end);
                int pr''', RESERVE),
    'identity: exhaustion is slept on': (
        APPEND, 'if (slot == -2) return -2;', '', IDENT),
    'identity: the second without a deadline restarts': (
        APPEND, 'if (!*until) *until = now + (renewable ? EFS_WAIT_B_MS : 1000);',
        '*until = now + (renewable ? EFS_WAIT_B_MS : 1000);', IDENT),
    'append: an occupied stage does not wait for the writers': (
        APPEND, 'rc = efs_client_unit_wait_writers(ino);\n                    /* K170: the flush may wait for cache room until the deadline. */\n                    if (rc == EFS_OK) ', '', STAGE),
    'append: a round of old units is free': (
        APPEND, 'held = 1;\n                    continue;\n                }\n                /* K171: BUSY ends',
        'held = 1;\n                    attempt--;\n                    continue;\n                }\n                /* K171: BUSY ends', STAGE),
    'append: a running publication is not waited for': (
        APPEND, 'rc=efs_open_append_published_wait(ino);', 'rc=EFS_OK;', 'test_append_reserve_budget'),
    'append: the publication wait keeps the stripe': (
        APPEND, '            efs_buf_pressure_unlock(append_mu(ino));*held=0;\n            append_release_sent(ino,id);\n',
        '            append_release_sent(ino,id);\n', 'test_append_reserve_budget'),
    'handoff: the wait ignores the publisher': (
        OPEN, 'efs_progress_merge(&publisher, r->append_pub->rec, &g_append_pub_cv);', '(void)0;', HANDOFF),
    'handoff: an end wakes nobody': (
        OPEN, '    efs_watch_drop(pub);\n    efs_cv_broadcast(&g_append_pub_cv);\n', '    efs_watch_drop(pub);\n', HANDOFF),
    'handoff: a row not its own is ended': (
        OPEN, 'if (!r || r->append_pub != pub)', 'if (!r)', HANDOFF),
    'handoff: a publication with no row stays watched': (
        OPEN, '    efs_watch_drop(pub);\n    efs_cv_broadcast(&g_append_pub_cv);\n    struct efs_open_ref *r = open_ref_find(ino);\n    if (!r || r->append_pub != pub)\n        return NULL;\n',
        '    efs_cv_broadcast(&g_append_pub_cv);\n    struct efs_open_ref *r = open_ref_find(ino);\n    if (!r || r->append_pub != pub)\n        return NULL;\n    efs_watch_drop(pub);\n', HANDOFF),
    'commit: silence ends the wait inside a scope': (DC, 'efs_wait_moved(&w, now);', '(void)0;', PROOF),
    'commit: the operation around hears nothing': (
        DC, 'efs_wait_event(); /* progress of an operation around this one */', '(void)0;', PROOF),
    'commit: an end of all wakes the proof only later': (DC, 'g->completed >= n || ', '(n == 0) || ', PROOF),
    'commit: the proof keeps no reserve': (
        DC, 'uint64_t proof_at = deadline - reserve;', 'uint64_t proof_at = deadline;', PROOF),
    'commit: the reserve is not capped': (DC, 'if (reserve > 5000) reserve = 5000;', '', PROOF),
    'commit: the sleep ignores the proof time': (
        DC, 'efs_wait_cond(&w, &g->cv, &g->mu, NULL, proof_at)', 'efs_wait_cond(&w, &g->cv, &g->mu, NULL, 0)', PROOF),
    'commit: the enclosing end is ignored': (DC, 'deadline = outer->absolute_ms;', '(void)0;', PROOF),
    'commit: any end counts as an answer': (
        DC, 'if (j->rc == EFS_OK) /* a refusal or a failure is no progress */\n', '', CUT),
    'commit: an answer is not stamped': (
        DC, 'j->group->answered_ms = efs_wait_now_ms();', '(void)0;', CUT),
    'stage: takes a free slot past a queued REPORT': (
        PUT, 'int slot = pub_get_locked(p->ino, 1, end);',
        '(void)end;\n    int slot = pub_has_locked(p->ino) ? -1 : pub_take_locked(p->ino, NULL, 0);', PREPARED),
    'stage: queued as a write, it joins the holder': (
        PUT, 'int slot = pub_get_locked(p->ino, 1, end);', 'int slot = pub_get_locked(p->ino, 0, end);', PREPARED),
    'stage: cached bytes in the way answer BUSY': (
        PUT, 'efs_client_append_stage_leave(p);\n            return EFS_ERR_AGAIN;',
        'efs_client_append_stage_leave(p);\n            return EFS_ERR_BUSY;', PREPARED),
    'kick: an earlier boundary wakes nobody': (
        PUT, '            /* Workers sleep to the old boundary. */\n            pthread_cond_broadcast(&g_client.meta_flush_cv);\n', '', BATCH),
    'kick: a shorter delay leaves the boundary': (
        PUT, 'if (!g_client.meta_flush_qn || delay_ms < g_client.meta_flush_delay_ms) {',
        'if (!g_client.meta_flush_qn) {', BATCH),
    'lock: the idle publisher holds it outside a scope': (
        APPEND, '        efs_wait_scope_enter(&scope, now + 1000);\n', '', 'test_append_idle_publish'),
    'lock: an append takes it past the deadline': (
        APPEND, 'return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY :\n           efs_qlock_lock',
        'return efs_qlock_lock', 'test_append_reserve_budget'),
    'lock: the flush takes it past the deadline': (
        APPEND, 'rc = expired ? EFS_ERR_BUSY : efs_qlock_lock(amu, ino, "flush");',
        'rc = efs_qlock_lock(amu, ino, "flush");', 'test_append_lock_attribution'),
    'lock: a writeback worker keeps its inode lock': (
        WB, '            efs_qlock_unlock(ilock);', '            (void)0;', 'test_wb_worker_budget'),
    'admission: a scope keeps the 800 ms': (
        ADMIT, 'if (!wait_deadline && !efs_wait_current())', 'if (!wait_deadline)', ADMITW),
    'slots: a freed slot wakes nobody': (
        PUT, 'efs_line_wake(&pub_room);\n    efs_line_wake(&report_room);', 'efs_line_wake(&report_room);', SLOTS),
    'slots: the line follows no holder': (
        PUT, 'efs_line_busy(&pub_room, (unsigned)i, rec);', '', SLOTS),
    'slots: an inode waiter follows no holder': (
        PUT, 'efs_watch_set(&pub_held[i], rec, &pub_cv);', '', SLOTS),
    'slots: a shared slot keeps the record of a writer that left': (
        PUT, 'pub_unfollow_locked(slot);\n        pub_moved_locked(slot);', 'pub_moved_locked(slot);', SLOTS),
    'slots: a leaving writer renews nobody': (
        PUT, 'pub_unfollow_locked(slot);\n        pub_moved_locked(slot);', 'pub_unfollow_locked(slot);', SLOTS),
    'slots: a wait takes no movement': (
        PUT, 'efs_wait_moved(&w, me.moved_ms);', '', SLOTS),
    'slots: a writer joins past a queued REPORT': (
        PUT, 'if (!report && !pub_behind_locked(me, ino, 0))', 'if (!report)', SLOTS),
    'slots: a REPORT passes a queued writer': (
        PUT, '(report || q->report)', '(((void)report, q->report))', SLOTS),
    'slots: a newcomer passes the line': (
        PUT, 'if (!turn && pub_room.head)', 'if (!turn && !pub_room.head && 0)', SLOTS),
    'slots: a refused caller renews those behind': (
        PUT, 'got >= 0 && q; q = q->next)', 'q; q = q->next)', SLOTS),
    'slots: a scope keeps the 30 s total': (
        PUT, 'if (efs_wait_current())\n        return 0;\n    uint64_t end', 'uint64_t end', SLOTS),
    'budget: a dropped record wakes nobody': (
        PUT, 'efs_line_wake(&report_room); /* fewer records in use */', '', SLOTS),
    'budget: a new low renews nobody': (
        'src/client/progress.c', 'if (is < 0) /* nearer', 'if (0) /* nearer', SLOTS),
    'budget: nearer is taken for room': (
        'src/client/progress.c', 'if (is > 0)\n                break;', 'if (is)\n                break;', SLOTS),
    'budget: any shortfall renews': (
        PUT, 'if (used >= *need->best)\n        return 0;\n    int first', 'if (used >= *need->best)\n        return -1;\n    int first', SLOTS),
    'budget: entering asks for no drain': (
        PUT, 'meta_flush_enqueue(0);\n        pthread_mutex_lock', 'pthread_mutex_lock', SLOTS),
    'budget: a scope keeps the 8 s total': (
        PUT, 'efs_wait_current() ? 0\n                               : efs_wait_now_ms() + report_admit_ms', 'efs_wait_now_ms() + report_admit_ms', SLOTS),
    'budget: a finished request asks for no drain': (
        PUT, 'if (waits) /* its records', 'if (0 && waits) /* its records', SLOTS),
    'budget: a landed record asks for no drain': (
        PUT, 'if (waits) /* a record landed', 'if (0 && waits) /* a record landed', SLOTS),
    'budget: a drain is asked with nobody waiting': (
        PUT, 'if (waits)\n        meta_flush_enqueue_in(0, delay_ms);',
        'if (waits || 1)\n        meta_flush_enqueue_in(0, delay_ms);', SLOTS),
    'budget: a failed REPORT asks at once': (
        PUT, 'report_drain_again(100);\n        return shape_rc;', 'report_drain_again(10);\n        return shape_rc;', SNAP),
    'budget: an applied REPORT asks for no drain': (
        PUT, 'if (rc == EFS_OK)\n            report_drain_again(10);', '(void)0;', LOOP),
    'budget: a failed send asks at once': (
        PUT, 'report_drain_again(100);\n    }\n    free(uheld);', 'report_drain_again(10);\n    }\n    free(uheld);', LOOP),
    'slots: a queue behind a slot wait follows nobody': (
        PUT, '(!held || pub_slot_holds(i, ino))', '(((void)held, pub_slot_holds(i, ino)))', SLOTS),
    'slots: a snapshot takes a held inode': (
        PUT, 'if (!pub_has_locked(r->ino))\n                (void)dirty_snap_take_record',
        'if (1)\n                (void)dirty_snap_take_record', SLOTS),
    'REPORT: a scope keeps the 8 s on the thread': (
        PUT, 'if (sync && !applied) {', 'if (sync) {', HELD),
    'REPORT: the loop narrows the deadline in a scope': (
        PUT, 'if (!applied && (!outer || outer > budget0 + 8000ull))', 'if (!outer || outer > budget0 + 8000ull)', LOOP),
    'REPORT: the loop ends at 8 s in a scope': (
        PUT, '(applied ? own_wait_expired(applied)\n                         : now >= budget0 + 8000ull)',
        '(now >= budget0 + 8000ull)', LOOP),
    'REPORT: its wait is never begun': (PUT, 'efs_wait_begin(applied);', '(void)0;', LOOP),
    'REPORT: a replay acknowledgement renews it': (
        PUT, 'efs_wait_until(own, NULL);', 'efs_wait_until(own, efs_wait_record());', LOOP),
    'REPORT: every replay renews it': (
        PUT, 'if (report_snap_live(&ds) < live)\n                    report_applied(applied);',
        '(void)live;\n                report_applied(applied);', LOOP),
    'REPORT: a record found applied renews nothing': (
        PUT, 'if (report_snap_live(&ds) < live)\n                    report_applied(applied);', '(void)live;', LOOP),
    'REPORT: a resolved replay renews nothing': (
        PUT, 'if (report_snap_live(&ds) < live)\n                report_applied(applied);', '(void)live;', LOOP),
    'REPORT: retired records are counted': (PUT, 'n += ds->chunk_inos[i] != 0;', 'n += 1;', LOOP),
    'REPORT: an applied publication is no progress': (
        PUT, '        if (cn)\n            report_applied(applied);\n', '', LOOP),
    'REPORT: inode records alone are progress': (
        PUT, '        if (cn)\n            report_applied(applied);\n', '        report_applied(applied);\n', LOOP),
    'REPORT: applied records stamp nothing': (PUT, '    efs_wait_event();\n    if (applied)', '    if (applied)', LOOP),
    'REPORT: a new publication keeps the old wait': (
        PUT, 'applied->since_ms = 0; /* the next run begins its own */', '', HELD),
    'REPORT: a recovery is sent after its wait is over': (
        PUT, ' ||\n            (applied && resolved_stale && own_wait_expired(applied)))', ')', HELD),
    'REPORT: an async publication gets a wait': (
        PUT, 'sync && efs_wait_current() ? &own : NULL', 'efs_wait_current() ? &own : NULL', HELD),
    'writeback: a queued job is not watched': (
        WB, 'efs_watch_set(&g_wb.queued[g_wb.tail], g_wb.q[g_wb.tail].rec,\n                      &g_wb.left);', '(void)0;', QUEUE),
    'writeback: a running job is not watched': (
        WB, 'efs_watch_set(&g_wb.running[wid], job.rec, &g_wb.left);', '(void)0;', WORKER),
    'writeback: a pop keeps the queued watch': (
        WB, 'efs_watch_drop(&g_wb.queued[g_wb.head]);', '', WORKER),
    'writeback: a finished job wakes no drain': (WB, '        efs_cv_broadcast(&g_wb.left);\n', '', WORKER),
    'writeback: a drain waits for later jobs': (
        WB, 'efs_wait_current() ? g_wb.seq : UINT64_MAX', 'UINT64_MAX', DRAIN),
    'writeback: a job leaving renews no drain': (
        WB, 'if (left < before) /* one of them left */\n            efs_wait_moved(&wait, efs_wait_now_ms());', '(void)before;', DRAIN),
    'writeback: queued records renew no drain': (
        WB, 'efs_progress_merge(set, g_wb.q[idx].rec, &g_wb.left);', '(void)0;', DRAIN),
    'writeback: running records renew no drain': (
        WB, 'if (set && g_wb.running[i].rec)\n            efs_progress_merge(set, g_wb.running[i].rec, &g_wb.left);', '(void)0;', DRAIN),
    'window: a window carries no record': (
        PW, 'efs_watch_set(&w->watch, efs_wait_record(), &put_win_cv);', '(void)0;', WIN),
    'window: any thread closes it': (
        PW, 'if (w->ino != ino || w->watch.rec != rec)', 'if (w->ino != ino + 0u * !rec)', WIN),
    'window: a close keeps the watch': (PW, '        efs_watch_drop(&w->watch); /* before', '        /* before', WIN),
    'window: a close wakes nobody': (PW, '    efs_cv_broadcast(&put_win_cv);\n    pthread_mutex_unlock', '    pthread_mutex_unlock', WIN),
    'window: a later window renews it': (PW, '        if (w->order > entry)\n            continue;\n', '        (void)entry;\n', WIN),
    'window: done once the entry windows are': (PW, '    return open;\n', '    (void)open;\n    return *left != 0;\n', WIN),
    'window: a close renews nothing': (
        PW, 'if (left < before) /* one of them closed */\n            efs_wait_moved(&wait, efs_wait_now_ms());', '(void)before;', WIN),
    'window: every look renews it': (PW, 'if (left < before) /* one', 'if (left < before + 4096u) /* one', WIN),
    'window: the openers renew nobody': (
        PW, 'efs_progress_merge(set, w->watch.rec, &put_win_cv);', '(void)set;', WIN),
    'window: a scope keeps the old bound': (PW, 'efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms', 'efs_wait_now_ms() + max_ms', WIN),
    'window: no bound without a scope': (PW, 'efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms', '0 * max_ms', WIN),
    'window: the reader gets a scope of its own': (
        PW, '    return put_win_wait(ino, 8000u);\n',
        '    struct efs_wait_scope scope;\n    efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());\n'
        '    int rc = put_win_wait(ino, 8000u);\n    efs_wait_scope_leave(&scope);\n    return rc;\n', WIN),
    'window: the reader waits longer than 8 s': (
        PW, 'return put_win_wait(ino, 8000u);', 'return put_win_wait(ino, 80000u);', WIN),
    'window: a steal opens none': (PUT, 'int window_rc = put_win_open(ino);', 'int window_rc = EFS_OK;', CALLERS),
    'window: a direct flush opens none': (PUT, 'if (put_win_open(ino) != EFS_OK) {', 'if (0) {', CALLERS),
    'window: a steal goes on without one': (PUT, 'if (window_rc != EFS_OK) {', 'if (0) {', CALLERS),
    'batch: the sender is not watched': (
        OWNER, 'efs_watch_set(&g_admit.sender[g], efs_wait_record(), &g_admit.answered);', '(void)0;', TICKET),
    'batch: the sender\'s progress renews nothing': (
        OWNER, 'efs_progress_merge(&sender, g_admit.sender[g].rec, &g_admit.answered);', '(void)0;', TICKET),
    'batch: a batch ahead renews nothing': (
        OWNER, 'batches = g_admit.batches[g];\n                efs_wait_moved(&wait, efs_wait_now_ms());',
        'batches = g_admit.batches[g];', TICKET),
    'batch: a queued ticket outlives its wait': (OWNER, 'if (!me.taken) {', 'if (0) {', TICKET),
    'batch: a taken ticket leaves': (OWNER, 'if (!me.taken) {', 'if (1) {', TICKET),
    'batch: a ticket that left stays queued': (
        OWNER, 'admit_unqueue(g, &me);', '(void)admit_unqueue;', TICKET),
    'batch: an unsent ticket takes the single form': (
        OWNER, 'rc = batched; /* 0 is EFS_OK: the single form */', '(void)batched;', TICKET),
    'batch: a scoped ticket waits as without': (
        OWNER, 'int follow = efs_wait_current() != NULL, ended', 'int follow = 0, ended', TICKET),
    'batch: an answer wakes no scoped ticket': (
        OWNER, 'efs_cv_broadcast(&g_admit.answered);\n        pthread_cond_broadcast', 'pthread_cond_broadcast', TICKET),
    'batch: the sender stays watched': (
        OWNER, 'efs_watch_drop(&g_admit.sender[g]); /* before', '/* before', TICKET),
    'slots: a waiter leaves no mark': (PUT, 'if (slot == PUB_HELD)\n', 'if (0)\n', SLOTS),
    'slots: every holder reads as waited for': (
        PUT, 'if (pub_slot_holds(i, ino))\n            pub_slots[i].wanted = 1;',
        'if (pub_slot_holds(i, ino) || 1)\n            pub_slots[i].wanted = 1;', SLOTS),
    'REPORT: a background send has no receive bound': (
        PUT, 'if (!sync && !outer)\n                efs_client_rpc_set_deadline_ms(report_clock_ms() +',
        'if (0 && !outer)\n                efs_client_rpc_set_deadline_ms(report_clock_ms() +', LOOP),
    'REPORT: a background pass keeps the send\'s deadline': (
        PUT, 'if (!sync && !outer)\n                efs_client_rpc_set_deadline_ms(0);', '', LOOP),
    'REPORT: a background pass never yields': (
        PUT, 'if (sync || !pub_wanted(pub))', 'if (1)', LOOP),
    'REPORT: a sync pass yields': (PUT, 'if (sync || !pub_wanted(pub))', 'if (!pub_wanted(pub))', LOOP),
    'REPORT: a pass nobody waits for yields': (
        PUT, 'if (sync || !pub_wanted(pub))', 'if (sync)', LOOP),
    'REPORT: no look for a waiter before the pause': (
        PUT, '            break;\n        if (attempt >= 7)', '            ;\n        if (attempt >= 7)', LOOP),
    'REPORT: a mark set during the pause is missed': (
        PUT, 'not after it. */\n        if (report_yields', 'not after it. */\n        if (0 && report_yields', LOOP),
    'errno: a late burst publication is EBUSY': (
        'src/client/efs_fuse/write.c',
        'efs_client_append_stage_free(stage);\n        return rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN ? -EAGAIN : fuse_stat_errno(rc);',
        'efs_client_append_stage_free(stage);\n        return fuse_stat_errno(rc);', 'test_append_prepared'),
    'errno: a late unit publication is EBUSY': (
        'src/client/efs_fuse/write.c',
        'if (rc != EFS_OK)\n            return rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN ? -EAGAIN : fuse_stat_errno(rc);',
        'if (rc != EFS_OK)\n            return fuse_stat_errno(rc);', 'test_append_prepared'),
    'REPORT: a late first send goes out': (
        PUT, '        if (!report_sent && slot_waited', '        if (0 && slot_waited', LOOP),
    'REPORT: re-sends are judged too': (
        PUT, '        if (!report_sent && slot_waited', '        if (slot_waited', LOOP),
    'REPORT: a pass that did not wait is judged': (
        PUT, 'slot_waited >= EFS_RPC_ANSWER_MS &&', '', LOOP),
}


# K172: write() takes K176's refusal mark once, and the unit gate follows the rule.
MUTANTS.update({
    'K172: write: the mark taken per pass': (
        ADMIT, 'rc = efs_fuse_write_pass(path, buf, size, offset, fi, refused);',
        'rc = efs_fuse_write_pass(path, buf, size, offset, fi, refused = efs_client_put_refused());', 'test_write_budget'),
    'K172: write_buf: the mark taken per pass': (
        ADMIT, 'rc = efs_fuse_write_buf_pass(path, buf, offset, fi, refused);',
        'rc = efs_fuse_write_buf_pass(path, buf, offset, fi, refused = efs_client_put_refused());', 'test_write_budget'),
    'K172: gate: a full store is not told': (
        ADMIT, 'fuse_write_full(refused) ? -ENOSPC : -EAGAIN', '((void)refused, -EAGAIN)', 'test_write_budget'),
    'K172: full: a fenced session is renamed': (
        ADMIT, 'return !efs_client_session_fenced() &&\n        (', 'return (', 'test_write_budget'),
    'K172: admission takes its own mark': (
        ADMIT, 'if ((rc == -EAGAIN || cut) && fuse_write_full(refused))',
        'if ((rc == -EAGAIN || cut) && fuse_write_full(((void)refused, efs_client_put_refused())))', 'test_pressure_admission'),
})


# The four entries' scopes. 'no absolute end' dies only on the field assert: the
# thread deadline clips the scope's waits too.
ENTRY = 'test_write_budget'
for path, function in (('src/client/efs_fuse/write.c', 'int efs_fuse_write'),
                       ('src/client/efs_fuse/write.c', 'int efs_fuse_write_buf'),
                       ('src/client/efs_fuse/append.c', 'int efs_append_flush_report'),
                       ('src/client/efs_fuse/append.c', 'int fuse_pressure_flush')):
    source = (root / path).read_text()
    a = source.index('struct efs_wait_scope scope;', source.index(f'\n{function}(') + 1)
    leave = 'efs_wait_scope_leave(&scope);'
    enter = 'efs_wait_scope_enter(&scope, previous);'
    assert enter in source[a:source.index(leave, a)], function
    block = source[a:source.index(leave, a) + len(leave)]
    name = function.split()[-1]
    decl = block[:block.index('\n')]
    for what, new in (('has no scope', block.replace(decl, '').replace(enter, '(void)previous;').replace(leave, '')),
                      ('keeps its scope', block.replace(leave, '')),
                      ('scope has no end', block.replace(enter, enter.replace('previous', 'previous & 0')))):
        MUTANTS[f'entry: {name} {what}'] = (path, block, new, ENTRY)

# K171 step 3: the privilege removal is the first thing each write entry does inside its scope and watch.
source = (root / 'src/client/efs_fuse/write.c').read_text()
for entry in ('write', 'write_buf'):
    a = source.index(f'\nint efs_fuse_{entry}(')
    a = source.index('    fuse_interrupt_watch();\n', a)
    end = f'        rc = efs_fuse_{entry}_run(NULL, '
    block = source[a:source.index(';\n', source.index(end, a)) + 2]
    watch = '    fuse_interrupt_watch();\n'
    removal = block[block.index('        fuse_write_remove_privileges('):block.index('    if (rc == 0)')]
    for what, new in (('privileges are not removed', block.replace(removal, '        (0 ? fuse_write_remove_privileges(ino, fi, 0, offset) : 0);\n')),
                      ('a refused removal still writes', block.replace('    if (rc == 0)\n', '')),
                      ('privileges removed before the watch',
                       block.replace(watch, '').replace('    if (rc == 0)\n', watch + '    if (rc == 0)\n'))):
        MUTANTS[f'K171: step 3: {entry}: {what}'] = ('src/client/efs_fuse/write.c', block, new, ENTRY)
MUTANTS['K171: step 3: write: the removal answers EBUSY'] = (
    'src/client/efs_fuse/write.c', 'return rc == -EBUSY ? -EAGAIN : rc;', 'return rc;', ENTRY)


# K191: the time left is judged before a reservation is sent.
GATE = '            if (end && left < EFS_RPC_ANSWER_MS) {'
MUTANTS.update({
    'K191: no floor': (TURN, 'return deadline && *left_ms < EFS_RPC_ANSWER_MS;', 'return deadline && !*left_ms;', LOOP),
    'K191: no deadline reads as no time': (TURN, 'return deadline && *left_ms < EFS_RPC_ANSWER_MS;',
                                           'return *left_ms < EFS_RPC_ANSWER_MS;', LOOP),
    'K191: only a first send is judged': (APPEND, GATE, '            if (!sent && end && left < EFS_RPC_ANSWER_MS) {', RESERVE),
    'K191: no floor on a reservation': (APPEND, GATE, '            if (end && !left) {', RESERVE),
    'K191: a refusal keeps the stage': (
        APPEND, '                if (stage) efs_client_append_stage_leave(stage);\n                rc = EFS_ERR_BUSY;\n',
        '                rc = EFS_ERR_BUSY;\n', STAGE),
})

# K171 step 3: no total over a write(), fsync() or close(); each wait ends for lack of its progress.
MAIN = 'src/client/efs_fuse/write.c'
MUTANTS.update({
    'step 3: a blocking write() keeps EAGAIN': (
        MAIN, 'return rc == -EAGAIN && !(fi && (fi->flags & O_NONBLOCK)) ? -EIO : rc;', '(void)fi; return rc;',
        'test_write_budget'),
    'step 3: an O_NONBLOCK write() gets EIO': (
        MAIN, 'return rc == -EAGAIN && !(fi && (fi->flags & O_NONBLOCK)) ? -EIO : rc;',
        '(void)fi; return rc == -EAGAIN ? -EIO : rc;', 'test_write_budget'),
    'step 3: a stop does not cancel the running drain': (
        APPEND, '    if (g_pressure.drain)\n        efs_wait_cancel(g_pressure.drain);', '', 'test_pressure_background'),
    'step 3: a drain begun after the stop runs on': (
        APPEND, '            if (g_pressure.stop)\n                efs_wait_cancel(g_pressure.drain);', '',
        'test_pressure_background'),
    'step 3: a job behind a silent one follows nothing': (
        WB, 'if (g_wb.running[i].rec)\n            efs_progress_merge(set, g_wb.running[i].rec, &g_wb.left);',
        '(void)set;', WORKER),
    'step 3: a killed call\'s job is started': (
        WB, ' || efs_progress_cancelled(job.rec))\n            rc = EFS_ERR_BUSY;', ')\n            rc = EFS_ERR_BUSY;', WORKER),
    'step 3: an identity wait renews nothing': (
        APPEND, 'if (slot == -1) { efs_wait_moved(&moving, stats_now_ms()); attempt--; continue; } /* K171: slept for an identity, no round */\n                if (slot < 0) { rc = EFS_ERR_BUSY; break; }\n            }',
        'if (slot == -1) { attempt--; continue; } /* K171: slept for an identity, no round */\n                if (slot < 0) { rc = EFS_ERR_BUSY; break; }\n            }', RESERVE),
    'step 3: the reservation loop has no end of its own': (
        APPEND, '||(end&&stats_now_ms()>=end)){', '){', RESERVE),
    'step 3: a scoped reservation keeps the count of 400': (
        APPEND, 'attempt < 400 || efs_wait_current(); attempt++', 'attempt < 400; attempt++', RESERVE),
    'step 3: a reservation without a scope has no count': (
        APPEND, 'attempt < 400 || efs_wait_current(); attempt++', 'attempt < 400 || efs_wait_current() || 1; attempt++', RESERVE),
    'step 3: a long replay round buys one more REPORT': (
        PUT, '(applied ? own_wait_expired(applied)', '(applied ? !(rounds == 1 && t_replay_ms >= 1000) && own_wait_expired(applied)', LOOP),
    'step 3: a recovery run gets a REPORT after its wait': (
        PUT, '(applied ? own_wait_expired(applied)', '(applied ? rounds && own_wait_expired(applied)', LOOP),
})

# K191: an unanswered abandon stays owed; no later reservation and no lease CLOSE
# of the file before the verdict.
OWED, LEASE = 'test_k191_owed_abandon', 'test_fuse_lease_retention'
ONE = 'test_k191_one_file'
OGATE = '            if (!file && append_file_taken(ino)) {'
MUTANTS.update({
    'K191: owed: an unanswered send ends the identity': (
        APPEND, '        o->used = 0;\n    } else {\n',
        '        o->used = 0;\n    } else {\n        efs_client_append_end(o->slot);\n', OWED),
    'K191: owed: the file is free before the identity ends': (
        APPEND, '        efs_client_append_end(o->slot);\n        o->used = 0;\n',
        '        o->used = 0;\n        efs_client_append_end(o->slot);\n', OWED),
    'K191: owed: no worker is started': (
        APPEND, 'g_owed.started = pthread_create(', 'g_owed.started = 0 && pthread_create(', OWED),
    'K191: owed: the pass starts no worker': (
        APPEND, 'if (append_owed_locked(0, 0))\n        append_owed_start_locked();',
        '(void)append_owed_locked(0, 0);', OWED),
    'K191: owed: the writer abandons past its scope end': (
        APPEND, 'while (stats_now_ms() < until && !efs_wait_over(&w)) {', 'while (stats_now_ms() < until) {',
        RESERVE),
    'K191: owed: a send has no bound of its own': (
        APPEND, '        efs_client_rpc_set_deadline_ms(until);\n        int rc =',
        '        int rc =', OWED),
    'K191: owed: BUSY is a verdict': (
        APPEND, 'return rc == EFS_OK || rc == EFS_ERR_FENCED ||', 'return rc == EFS_OK || rc == EFS_ERR_BUSY || rc == EFS_ERR_FENCED ||', OWED),
    'K191: owed: a gone file is sent for ever': (
        APPEND, 'rc == EFS_ERR_PROTO || rc == EFS_ERR_NOT_FOUND ||', 'rc == EFS_ERR_PROTO ||', OWED),
    'K191: owed: a fenced session keeps sending': (
        APPEND, '           efs_client_session_fenced();\n}\n\nstatic void *append_owed_main',
        '           (0 && efs_client_session_fenced());\n}\n\nstatic void *append_owed_main', RESERVE),
    'K191: owed: the answer wakes nobody': (APPEND, '    efs_cv_broadcast(&g_owed.cv);\n', '', OWED),
    'K191: owed: every file is held by any': (
        APPEND, '(!ino || g_owed.e[i].ino == ino)', '(1 || !ino || g_owed.e[i].ino == ino)', OWED),
    'K191: owed: a waiter does not wait': (
        APPEND, 'while (rc == EFS_OK && append_owed_locked(ino, 1))',
        'while (0 && rc == EFS_OK && append_owed_locked(ino, 1))', OWED),
    'K191: owed: the worker sends one being sent': (
        APPEND, 'int take = o->used && !o->busy && !g_owed.stop;', 'int take = o->used && !g_owed.stop;', OWED),
    'K191: owed: destroy does not stop the worker': (APPEND, '    g_owed.stop = 1;\n', '', OWED),
    'K191: owed: a stopped mount starts a worker': (
        APPEND, 'if (!g_owed.started && !g_owed.stop)', 'if (!g_owed.started)', OWED),
    'K191: owed: pace: every unanswered send is a kick': (
        APPEND, 'if (o->fresh) { o->fresh = 0; append_owed_kick(); }', 'append_owed_kick();', OWED),
    'K191: owed: pace: a new owed one waits out the pause': (
        APPEND, 'if (o->fresh) { o->fresh = 0; append_owed_kick(); }', '', OWED),
    'K191: owed: pace: a waiter waits out the pause': (
        APPEND, '        append_owed_kick();\n    }', '    }', OWED),
    'K191: owed: pace: a waiter starts no sender': (
        APPEND, '        append_owed_start_locked();\n        append_owed_kick();', '        append_owed_kick();', OWED),
    'K191: owed: pace: no leader hook': (
        APPEND, '__atomic_store_n(&efs_client_leader_moved, append_owed_leader_moved, __ATOMIC_RELEASE);',
        '(void)append_owed_leader_moved;', OWED),
    'K191: owed: pace: a leader noted by its own send is a kick': (
        APPEND, 'if (!t_owed_worker)\n        append_owed_kick();', 'append_owed_kick();', OWED),
    'K191: owed: pace: a new leader is told to nobody': (
        TURN, '        if (moved)\n            moved();\n', '        (void)moved;\n', 'test_client_leader_forget'),
    'K191: owed: pace: a kick during a round is lost': (
        APPEND, 'else append_owed_pause(attempt++, seen);',
        'else { seen = __atomic_load_n(&g_owed.kicks, __ATOMIC_ACQUIRE); append_owed_pause(attempt++, seen); }', OWED),
    'K191: owed: pace: a kick starts the ladder again': (
        APPEND, 'else append_owed_pause(attempt++, seen);',
        'else { append_owed_pause(attempt++, seen); '
        'if (__atomic_load_n(&g_owed.kicks, __ATOMIC_ACQUIRE) != seen) attempt = 0; }', OWED),
    'K191: owed: pace: a send at its bound is paced': (
        APPEND, 'early += !answered && now < until;', 'early += !answered;', OWED),
    'K191: owed: pace: no pause': (APPEND, 'early += !answered && now < until;', '(void)until;', OWED),
    'K191: owed: pace: destroy waits out the pause': (
        APPEND, '    efs_cv_broadcast(&g_owed.retry);\n    if (started)', '    if (started)', OWED),
    'K171: drain: no known outcome is forgotten': (
        ADMIT, '                unknown = 1;\n                if (!first_held) first_held = ino;\n                continue;\n            }\n            if (rc != EFS_OK)',
        '                if (!first_held) first_held = ino;\n                continue;\n            }\n            if (rc != EFS_OK)', ADMITA),
    'K171: drain: a lost file is drained again': (
        ADMIT, 'if (l < nlost ? (dead >> l & 1) || (!(back >> l & 1) && !second) : nlost == LOST_MAX) {',
        'if (l < nlost ? ((void)second, (void)back, (void)dead, 0) : nlost == LOST_MAX) {', ADMITA),
    'K171: drain: no second drain': (ADMIT, '                second = 1;\n', '                second = 0;\n', ADMITA),
    'K171: drain: a second drain beside another file': (
        ADMIT, 'if (second || drained + contended != before)',
        'if (second || (drained + contended != before && 0))', ADMITA),
    'K171: drain: a file that failed twice goes on': (ADMIT, 'dead |= UINT64_C(1) << l;', 'dead |= 0;', ADMITA),
    'K171: drain: a file that works again stays out': (ADMIT, 'back |= UINT64_C(1) << l;', 'back |= 0;', ADMITA),
    'K171: drain: others go again after one was freed': (ADMIT, '            second = 0;     /*', '            /*', ADMITA),
    'K171: drain: the second lost drain\'s room is not seen': (
        ADMIT, '                    recheck = 1;\n', '', ADMITA),
    'K171: drain: only one lost file is kept': (ADMIT, 'lost[nlost++] = ino;', 'lost[0] = ino; nlost = 1;', ADMITA),
    'K171: drain: a full set drains on': (
        ADMIT, ': nlost == LOST_MAX) {', ': nlost == LOST_MAX && !(nlost = 0)) {', ADMITA),
    'K171: drain: a lost file met again is forgotten': (
        ADMIT, '                unknown = 1;\n                if (!first_held) first_held = ino;\n                continue;\n            }\n            selections++;',
        '                if (!first_held) first_held = ino;\n                continue;\n            }\n            selections++;', ADMITA),
    'K171: drain: a later drain that works ends nothing': (
        ADMIT, '            unknown = 0;\n            first_held = 0;', '            first_held = 0;', ADMITA),
    'K171: drain: ends EAGAIN': (ADMIT, 'return unknown ? -EIO : -EAGAIN;', 'return (void)unknown, -EAGAIN;', ADMITA),
    'K171: drain: no retry of a pass that published nothing': (
        ADMIT, '                    efs_buf_pressure_scratch(efs_dcache_puts_done() != done);\n                } else {',
        '                } else {', MEMORY),
    'K171: failed report: nothing asks': (
        PUT, '            report_ask_failed();\n        }', '        }', LOOP),
    'K171: failed report: asks beside the one asked before': (
        PUT, '!(pub_retrying && (pub_has_locked(pub_retrying) || idirty_find(pub_retrying)))', '1', SLOTS),
    'K171: failed report: one in its slot does not count': (
        PUT, 'pub_has_locked(pub_retrying) || idirty_find', 'idirty_find', SLOTS),
    'K171: failed report: a slot left does not end it': (
        PUT, '        pub_retrying = 0;\n    pub_moved_locked', '        (void)0;\n    pub_moved_locked', SLOTS),
    'K171: failed report: a published file is asked for': (
        PUT, '                    continue; /* published since */', '                    (void)0;', SLOTS),
    'K171: failed report: queued with no pool': (
        PUT, 'if (g_client.meta_flush_started &&\n        !(pub_retrying', 'if (!(pub_retrying', SLOTS),
    'K171: failed report: a file is kept twice': (
        PUT, 'while (i < pub_failed_n && pub_failed[i] != ino)', 'while (i < pub_failed_n)', SLOTS),
    'K171: failed report: too many are dropped': (
        PUT, '    pub_failed_n++;\n}', '    pub_failed_n += i < PUB_SLOTS;\n}', SLOTS),
    'K171: failed report: the marks put back are not recorded': (
        PUT, '        if (r)\n            pub_fail_locked(ds->chunk_inos[i]);\n', '', PRESS),
    'K171: claim: a lost one is forgotten': (
        PUT, 'g_reclaim.owed += claimed - stored < whole ? claimed - stored : whole;', '(void)(claimed + whole);', COUNT),
    'K171: claim: one another thread took counts as lost': (
        PUT, '                    if (st < 0) {\n                        claimed++;', '                    if (st <= 0) {\n                        claimed++;', COUNT),
    'K171: claim: a gone one counts as lost': (
        PUT, '                    if (st < 0 && dcache_retire_gone(pino, pci, st))\n                        continue;\n',
        '                    if (st < 0 && dcache_retire_gone(pino, pci, st)) {\n                        claimed++;\n'
        '                        whole += (uint32_t)pwhole;\n                        continue;\n                    }\n', COUNT),
    'K171: claim: a settled failure is owed': (
        PUT, '        p->ok += rc == EFS_OK;', '        p->ok += p->jobs[i].rc == EFS_OK;', MEMORY),
    'K171: claim: nothing is given back': (
        PUT, '                __atomic_add_fetch(&g_reclaim.complete, back, __ATOMIC_SEQ_CST);\n', '', COUNT),
    'K171: claim: all are given back at once': (
        PUT, 'g_reclaim.owed < stored ? g_reclaim.owed : stored;', 'g_reclaim.owed;', COUNT),
    'K171: claim: given back after a full refusal': (
        PUT, '        if (!refused) {\n            g_reclaim.owed', '        if (1) {\n            g_reclaim.owed', COUNT),
    'K171: claim: a stored PUT is not counted': (
        PUT, '        p->ok += rc == EFS_OK;', '        p->ok += 0;', SHARD),
    'K201: kick: asks while another upload is under way': (
        'src/client/write.c', '    if (put_win_busy(ino))\n        return;\n    pthread_mutex_lock', '    if (0 && put_win_busy(ino))\n        return;\n    pthread_mutex_lock', SLOTS),
    'K201: kick: a landing is not noted': (
        'src/client/write.c', '        r->arrived = 1;\n', '', SLOTS),
    'K201: kick: every record asks': (
        'src/client/write.c', 'int ask = r && r->arrived;', 'int ask = r != NULL;', SLOTS),
    'K201: kick: a landing asks for nothing': (
        'src/client/write.c', '    } else {\n        report_idle_ask(ino);\n    }', '    }', SLOTS),
    'K201: kick: a file REPORT leaving asks nobody': (
        'src/client/write.c', '        report_idle_ask(only_ino);\n        return;', '        return;', SLOTS),
    'K201: kick: a whole-set REPORT leaving asks nobody': (
        'src/client/write.c', '            report_idle_ask(ds->ino_keys[i]);', '            (void)0;', SLOTS),
    'K201: kick: a round with nothing to send asks nobody': (
        'src/client/write.c', 'report_units_remark(uheld, nuheld);\n        report_release(pub, only_ino, &ds);', 'report_units_remark(uheld, nuheld);\n        pub_release(pub);', SLOTS),
    'K201: kick: an applied round asks nobody': (
        'src/client/write.c', '         * in-flight. */\n        report_release(pub, only_ino, &ds);', '         * in-flight. */\n        pub_release(pub);', SLOTS),
    'K201: kick: a failed round asks nobody': (
        'src/client/write.c', '        report_snapshot_lock(only_ino);\n        dirty_snap_remark_locked(&ds);\n        report_release(pub, only_ino, &ds);', '        report_snapshot_lock(only_ino);\n        dirty_snap_remark_locked(&ds);\n        pub_release(pub);', SLOTS),
    'K201: kick: a completed upload asks nobody': (
        'src/client/write.c', '    put_win_close(job->ino);\n    report_idle_ask(job->ino);', '    put_win_close(job->ino);', CALLERS),
    'K201: kick: a failed steal asks nobody': (
        'src/client/write.c', '            report_idle_ask(ino);\n            return fetch_rc;', '            return fetch_rc;', CALLERS),
    'K201: kick: a reclaim upload asks nobody': (
        'src/client/write.c', '            meta_flush_queue(ino, 10);\n        if (retired)', '            if (0) meta_flush_queue(ino, 10);\n        if (retired)', CALLERS),
    'K201: kick: no window is ever open': (
        PW, '    return w != NULL;\n', '    return w == NULL && 0;\n', SLOTS),
    'K191: the send gate is open': (
        APPEND, OGATE, '            if (0 && !file && append_file_taken(ino)) {', RESERVE),
    'K191: the gate counts an attempt': (
        APPEND, '                held = 1;\n                attempt--;\n                continue;\n            }\n            if (slot < 0)',
        '                held = 1;\n                continue;\n            }\n            if (slot < 0)', RESERVE),
    'K191: the gate keeps the stage': (
        APPEND, '                if (stage) efs_client_append_stage_leave(stage);\n                efs_buf_pressure_unlock(append_mu(ino)); held = 0;\n',
        '                efs_buf_pressure_unlock(append_mu(ino)); held = 0;\n', STAGE),
    'K191: owed only after the stripe is given back': (
        APPEND, '''        append_owe(o);
        file = NULL; slot = -1;
        if (held) { efs_buf_pressure_unlock(append_mu(ino)); held = 0; }
''', '''        if (held) { efs_buf_pressure_unlock(append_mu(ino)); held = 0; }
        append_owe(o);
        file = NULL; slot = -1;
''', RESERVE),
    # The hold: one unresolved reservation of a file at a time in a mount.
    'K191: hold: not taken': (
        APPEND, 'if (!file) file = append_hold(ino, len, &q, slot);', '(void)append_hold;', RESERVE),
    'K191: hold: another write finds the file free': (
        APPEND, 'int taken = append_owed_locked(ino, 1);', 'int taken = append_owed_locked(ino, 0);', ONE),
    'K191: hold: counts as an owed abandon': (APPEND, '(held_too || !g_owed.e[i].held)', '(held_too || 1)', OWED),
    'K191: hold: a waiter passes it': (
        APPEND, 'while (rc == EFS_OK && append_owed_locked(ino, 1))',
        'while (rc == EFS_OK && append_owed_locked(ino, 0))', OWED),
    'K191: hold: the worker sends it': (APPEND, '.used = 1, .busy = 1, .held = 1 };', '.used = 1, .held = 1 };', OWED),
    'K191: hold: given up it stays one': (APPEND, '    o->held = 0;\n', '', OWED),
    'K191: hold: kept after a fence before a long wait': (
        APPEND, '    append_owed_settle(*id->file, 1); /* no copy applied: identity and file are free */\n',
        '    efs_client_append_end(*id->slot);\n', RESERVE),
    'K191: hold: kept after a delivered foreign fence': (
        APPEND, 'append_owed_settle(file, 1); file = NULL;\n                    slot = -1;',
        'efs_client_append_end(slot); file = NULL;\n                    slot = -1;', RESERVE),
    'K191: hold: kept after the grant': (
        APPEND, 'if (file) { append_owed_settle(file, 1); file = NULL; slot = -1; }',
        'if (file) { efs_client_append_end(slot); file = NULL; slot = -1; }', RESERVE),
    'K191: an unanswered final abandon ends its identity': (
        APPEND, 'efs_wait_scope_leave(&cut);\n        append_owed_settle(o, answered);',
        'efs_wait_scope_leave(&cut);\n        append_owed_settle(o, 1); (void)answered;', RESERVE),
    'K191: a refused extent is not abandoned': (APPEND, '|| too_big) && sent', ') && sent', RESERVE),
    'K191: a CLOSE is sent while owed': (
        OPEN, '    if (owner->leased && append_abandon_owed(ino))\n        return EFS_ERR_BUSY;\n', '', LEASE),
    'K191: an owed CLOSE waits for a position': (
        OPEN, 'return waiting && !append_abandon_owed(ino);', 'return waiting;', LEASE),
    'K191: an owed CLOSE takes a turn': (
        OPEN, '(r->close_pending && !(owed && append_abandon_owed(r->ino)))', '(r->close_pending || (owed & 0))', LEASE),
    'K191: a stop passes while owed': (
        OPEN, 'lease_rc = EFS_ERR_BUSY; /* K191: a controlled stop is refused */', '(void)0;', LEASE),
})

# K171: the RPC and identity loops of a wait scope. No attempt cap and no
# thread deadline there; B and the scope end them.
OPID, SESSION, MAPGET = 'test_opid_admission', 'test_publication_session_rpc', 'test_getchunks_budget'
LADDER, PROGRESS = 'test_metadata_retry_budget', 'src/client/progress.c'
BOUNDED = 'int bounded=efs_client_rpc_bounded();'
CAPPED = 'int bounded=efs_client_rpc_deadline_ms()!=0;'


def nth(path, old, new, after, test):
    """The first `old` after the line `after`, as one unique block."""
    source = (root / path).read_text()
    start = source.index(after)
    block = source[start:source.index(old, start) + len(old)]
    return path, block, block[:-len(old)] + new, test


for where, after, test in (
        ('session command', 'static int session_command_reply(', SESSION),
        ('put ticket', 'static int rpc_put_ticket(', RPC),
        ('degraded mark', 'int efs_client_rpc_degraded_mark(', RPC)):
    MUTANTS[f'scope-loop: {where} left on the thread deadline'] = nth(TURN, BOUNDED, CAPPED, after, test)
for where, after in (('shard ladder', 'static int rpc_send_recv_shard_once('),
                     ('dual ladder', 'static int rpc_send_recv_dual_once(')):
    MUTANTS[f'scope-loop: {where} left on the thread deadline'] = nth(
        TURN, 'int deadline_bounded = efs_client_rpc_bounded();',
        'int deadline_bounded = efs_client_rpc_deadline_ms() != 0;', after, LADDER)
MUTANTS.update({
    'scope-loop: the dual ladder has no end': (
        TURN, 'if (efs_wait_current() && efs_wait_over(&w))\n', 'if (0)\n', LADDER),
    'scope-loop: the shard ladder ends by the thread deadline alone': nth(
        TURN, 'if (efs_wait_over(&w))\n', 'if (efs_client_rpc_past_deadline())\n',
        'static int rpc_send_recv_shard_once(', LADDER),
    'scope-loop: the chunk map keeps 16 attempts': (
        TURN, 'for (unsigned attempt = 0; scoped || attempt < 16; attempt++) {',
        'for (unsigned attempt = 0; attempt < 16; attempt++) {', MAPGET),
    'scope-loop: two hints spin without a pause': (
        TURN, 'if ((!target || attempt >= 15) && (last ||', 'if (!target && (last ||', MAPGET),
    'scope-loop: a refused session command is progress': (
        TURN, 'if(reply.rc==EFS_OK) efs_wait_event();', 'efs_wait_event();', SESSION),
    'scope-loop: a refused ticket is progress': nth(
        TURN, 'if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;\n',
        'if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;\n        efs_wait_event();\n',
        'static int rpc_put_ticket(', RPC),
    'scope-loop: the unscoped sender loses its caps': (
        OWNER, 'own.follow_only = 1;', '', 'test_put_ticket_owner'),
    'scope-loop: a follow-only scope ends loops': (
        PROGRESS, 't_scope && !t_scope->follow_only ?', 't_scope ?', 'test_k171_progress'),
    'scope-loop: a follow-only scope drops the caps': (
        PROGRESS, '(t_scope && !t_scope->follow_only) || efs_net_deadline_ms() != 0',
        't_scope || efs_net_deadline_ms() != 0', 'test_k171_progress'),
    'identity: a turn does not renew the sleep': (APPEND, '        *until = 0;\n', '        (void)0;\n', RESERVE),
    'identity: a scoped sleep has one second': (
        APPEND, 'renewable = efs_wait_current() != NULL;', '', RESERVE),
    'identity: a scoped admission ignores the scope': (
        TURN, 'if (scoped ? efs_wait_over(&w) :\n            now_ms', 'if (now_ms', OPID),
    'identity: an ended identity renews nothing': (
        TURN, 'efs_wait_moved(&w, now_ms);', '', OPID),
    # Commit 4: the receipt lookup
    'lookup: the re-send picks the silent member': (TURN, 'rpc_tl_avoid = silent;', '(void)silent;', LOOKUP),
    'lookup: the dual loop forgets whom to try last': (
        TURN, 'efs_node_id_t skip = rpc_tl_avoid;', 'efs_node_id_t skip = 0;', LOOKUP),
    'lookup: a turn lasts as long as the lookup': (
        TURN, 'turn = EFS_RECEIPT_TURN_MS;\n', 'turn = 600000;\n', LOOKUP),
    'lookup: an unanswered query is dropped': (
        TURN, '*held = conn;\n            return EFS_ERR_NET;',
        'efs_client_conn_drop(nid, conn);\n            return EFS_ERR_NET;', LOOKUP),
    'lookup: no last look': (
        TURN, 'if (rpc_writer_retry_pause(pass < 3 ? pass : 3) != EFS_OK)\n            end = 0;',
        'if (rpc_writer_retry_pause(pass < 3 ? pass : 3) != EFS_OK)\n            break;', LOOKUP),
    'lookup: unanswered connections stay checked out': (
        TURN, 'efs_client_conn_drop((efs_node_id_t)(i + 1), held[i]);', '(void)0;', LOOKUP),
    'lookup: a scoped one ends after 8 s': (
        TURN, 'end = efs_wait_until(&w, NULL);', 'end = efs_wait_until(&w, NULL);\n        end = start + 8000;',
        LOOKUP),
    'lookup: no step for the waiters behind it': (
        TURN, 'efs_step_begin(&step, EFS_WAIT_B_MS);', '(void)0;', LOOKUP),
    'lookup: a resolved one is no progress': (
        TURN, 'efs_step_progress(&step);\n    else if', 'efs_step_end(&step);\n    else if', LOOKUP),
    'lookup: a scoped one is clipped by the REPORT': (
        PUT, '        efs_client_rpc_set_deadline_ms(completion_deadline);\n        rc = efs_client_rpc_report_resolve(',
        '        if (applied)\n            completion_deadline = efs_wait_now_ms() + 8000;\n'
        '        efs_client_rpc_set_deadline_ms(completion_deadline);\n        rc = efs_client_rpc_report_resolve(', LOOP),
    # Commit 4: the member connection wait on the monotonic clock
    'conn: the condition on the wall clock': (
        NODES, 'pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) ||', '0 ||', CHECKOUT),
    'conn: the slice end on the wall clock': (
        NODES, 'clock_gettime(CLOCK_MONOTONIC, &ts);\n            int64_t wait = admission_end - now;',
        'clock_gettime(CLOCK_REALTIME, &ts);\n            int64_t wait = admission_end - now;', CHECKOUT),
})


# A background REPORT that found no slot (review of the third hand-over, point 2).
_M = 'K171: missed ask: '
MUTANTS.update({
    _M + 'nothing is recorded': (PUT, '        pub_miss_locked(ino);\n    return slot;', '        (void)ino;\n    return slot;', SLOTS),
    _M + 'a held file is recorded too': (PUT, '    if (slot == PUB_FULL)\n        pub_miss_locked(ino);', '    if (slot < 0)\n        pub_miss_locked(ino);', SLOTS),
    _M + 'a release asks nothing': (PUT, '    if (pub_missed_n)\n        pub_ask_missed_locked();\n', '', SLOTS),
    _M + 'one release asks for all': (PUT, '            meta_flush_queue(ino, 10);\n            return;\n', '            meta_flush_queue(ino, 10);\n', SLOTS),
    _M + 'a published file ends the chain': (PUT, 'if (!ino || idirty_find(ino)) {', 'if (1) {', SLOTS),
    _M + 'the whole-set ask is lost': (PUT, 'if (!ino || idirty_find(ino)) {', 'if (idirty_find(ino)) {', SLOTS),
    _M + 'a file is kept twice': (PUT, 'while (i < pub_missed_n && pub_missed[i] != ino)', 'while (i < pub_missed_n)', SLOTS),
    _M + 'too many are dropped': (PUT, '    pub_missed_n++;\n}', '    pub_missed_n += i < PUB_SLOTS;\n}', SLOTS),
    _M + 'queued with no pool': (PUT, '    if (!g_client.meta_flush_started)\n        return;\n    if (pub_missed_n > PUB_SLOTS)', '    if (pub_missed_n > PUB_SLOTS)', SLOTS),
})


# A SIGKILLed process's exit FLUSH (step 3, outcome 2).
_X, _XF, _XL, _XT = ('K171: step 3: exit: ', 'src/client/efs_fuse/write.c', 'src/client/efs_fuse/ll_run.c',
                     'test_k171_exit_flush')
MUTANTS.update({
    _X + 'any exit code counts': (_XF, '!strcmp(word, "9");', 'strcmp(word, "0");', _XT),
    _X + 'a task that is not exiting counts': (_XF, '(flags & FUSE_PF_EXITING) && !strcmp', '(flags | 1) && !strcmp', _XT),
    _X + 'the name ends at its first parenthesis': (_XF, "char *at = strrchr(line, ')')", "char *at = strchr(line, ')')", _XT),
    _X + 'a virtual file counts': (_XF, 'virt_kind(file) || !caller_killed_exiting', '!caller_killed_exiting', _XT),
    _X + 'a joined FLUSH asks for no pass': (_XF, '            g_behind[i].again = 1;', '', _XT),
    _X + 'every worker may run one': (_XF, 'workers / 4 < FUSE_FLUSH_BEHIND_MAX ? (int)(workers / 4)',
        'workers < FUSE_FLUSH_BEHIND_MAX ? (int)workers', _XT),
    _X + 'the cap ignores the setting': (_XF, 'i < g_behind_slots && ', 'i < FUSE_FLUSH_BEHIND_MAX && ', _XT),
    _X + 'one inode takes two slots': (_XF, 'if (g_behind[i].ino == file) {', 'if (0) {', _XT),
    _X + 'a slot is never freed': (_XF, '    g_behind[slot].ino = 0;\n', '', _XT),
    _X + 'the reply waits for the flush': (
        _XL, '        fuse_reply_err(req, 0);\n        efs_fuse_flush_behind(early);',
        '        efs_fuse_flush_behind(early);\n        fuse_reply_err(req, 0);', _XT),
    _X + 'the request stays the thread\'s after its reply': (
        _XL, '        t_req = NULL;\n        fuse_reply_err(req, 0);\n        efs_fuse_flush_behind',
        '        fuse_reply_err(req, 0);\n        efs_fuse_flush_behind', _XT),
})

def run(test, path=None, text=None):
    """(exit status or None for a hang, stderr)"""
    with tempfile.TemporaryDirectory(prefix='efs-k171-pool-mut-') as d:
        for tree in ('src', 'include', 'deps', 'tests'):
            shutil.copytree(root / tree, Path(d) / tree,
                            ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        if path:
            (Path(d) / path).write_text(text)
        child = subprocess.Popen(
            [sys.executable, f'tests/{test}.py'], cwd=d, env={**os.environ, 'TMPDIR': d},
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors='replace',
            start_new_session=True)
        try:
            _, err = child.communicate(timeout=LIMIT_S)
            return child.returncode, err
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            _, err = child.communicate()
            return None, err


def judge(item):
    name, (path, old, new, test) = item
    source = (root / path).read_text()
    assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
    rc, err = run(test, path, source.replace(old, new))
    # A build error would prove nothing.
    killed = rc is None or (rc != 0 and 'error:' not in err and any(
        s in err for s in ('ssert', 'FAIL ', 'progress-contract', 'TimeoutExpired', 'SIGSEGV',
                           'SIGABRT'))) # an assert whose text the harness printed to stdout
    why = ('time limit' if rc is None else 'hang' if 'TimeoutExpired' in err else
           'crash' if 'SIGSEGV' in err else 'assertion')
    return killed, name, f'{test}: {why}', err


# Arguments, if any, select the mutants whose name holds one of them.
chosen = {n: m for n, m in MUTANTS.items() if not sys.argv[1:] or any(a in n for a in sys.argv[1:])}
assert chosen, 'no mutant matches'
for test in sorted({m[-1] for m in chosen.values()}):
    rc, err = run(test)
    assert rc == 0, f'the unmutated {test} must pass:\n{err}'
with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(judge, chosen.items()))
for killed, name, where, err in results:
    print(f'{"KILLED " if killed else "SURVIVED"} {name}: {where}')
    if not killed:
        print(err[-1500:])
survivors = sum(not r[0] for r in results)
print(f'{len(results) - survivors} of {len(results)} killed')
sys.exit(1 if survivors else 0)
