#!/usr/bin/env python3
"""K347: fsync() waiting for a file's append lock fails only when the file stops moving.

Real progress.c on a stepped clock, with the real append-lock table, the real
FUSE interrupt watch and the real places that learn data was stored (a PUT
reply, an applied REPORT record). The holder keeps the lock and records nothing
unless the case says so. Every case asserts the time the waiter ended at.
EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1 build it under a sanitizer (Linux).
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc, linehooks, sanitize_env

root = Path(__file__).resolve().parents[1]
fuse = csrc.module('efs_fuse')
w = (root / 'src/client/write.c').read_text()


def fn(src, prefix):
    a = src.index(prefix)
    return src[a:src.index('\n}', a) + 2] + '\n'


a = fuse.index('#define APPEND_MU_N 64')
table = fuse[a:fuse.index('/* Close:', a)]

code = r'''
#include "client_internal.h"
#include "progress.h"
static __thread struct efs_progress *t_bg_report;
#include "rw_span.h"
#include "efs/protocol.h"
#include "efs/put_upload.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
''' + linehooks.C + r'''
static __thread uint64_t net_dl; /* the call deadline of a read() */
uint64_t efs_net_deadline_ms(void){return net_dl;}
int efs_client_rpc_past_deadline(void){return 0;}
void efs_buf_pressure_unlock(struct efs_qlock *l){efs_qlock_unlock(l);}
void efs_buf_pressure_watch(struct efs_qlock *l,int on){(void)l;(void)on;}
struct efs_qlock *append_mu(efs_ino_t ino);
''' + table + r'''
/* The FUSE watch: what makes a call's wait killable. */
typedef void *fuse_req_t;
static __thread fuse_req_t t_req;
struct fuse_ctx { int pid; };
static const struct fuse_ctx *fuse_req_ctx(fuse_req_t r){static const struct fuse_ctx c={1};(void)r;return &c;}
static void fuse_req_interrupt_func(fuse_req_t r,void (*f)(fuse_req_t,void *),void *d){(void)r;(void)f;(void)d;}
static int sigkill_pending(int tid){(void)tid;return 1;}
''' + fn(fuse, 'static void fuse_call_interrupted(') + fn(fuse, 'static void fuse_interrupt_watch(void)') \
  + fn(fuse, 'static int fuse_interrupt_end(') + r'''
/* A PUT reply. */

static uint8_t reply_status=EFS_PUT_CHUNK_OK;
int efs_conn_recv_put_reply(struct efs_conn *c,uint8_t *t,uint8_t *status,uint8_t *path,uint64_t *epoch,uint64_t *ack,struct efs_put_full *full){
    (void)c;(void)full;*epoch=1;*ack=0;*path=0xff;*t=EFS_MSG_PUT_CHUNK_REPLY;*status=reply_status;return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
void efs_client_node_note_fail(efs_node_id_t n){(void)n;}
void efs_client_node_note_ok(efs_node_id_t n){(void)n;}
uint64_t efs_client_commit_note(efs_node_id_t n){(void)n;return 1;}
static void put_full_accepted(efs_node_id_t n){(void)n;}
static int put_full_refused(efs_node_id_t n,const struct efs_put_full *a){(void)n;(void)a;return 0;}
__thread void (*efs_client_recall_progress)(efs_ino_t);
''' + fn(w, 'static int put_recv_reply(') + fn(w, 'static void report_applied(') + r'''
#define INO 6974u
static int spans, killable=1, plain, waiter_rc=-1, done, post_over=-1;
static struct efs_qlock stripe; /* a lock of no one file, as the writeback's */
static uint64_t done_at;
static struct efs_progress *waiter_rec;

static void *waiter(void *arg){
    (void)arg;
    struct efs_wait_scope s; efs_wait_scope_enter(&s,0);
    t_req=killable?(void *)1:NULL;
    fuse_interrupt_watch();
    struct efs_rw_span span;
    if(spans) assert(!efs_rw_write_begin(&span,INO,0,UINT32_MAX)); /* as an O_APPEND write() */
    __atomic_store_n(&waiter_rec,efs_wait_record(),__ATOMIC_RELEASE);
    waiter_rc=plain?efs_qlock_lock(&stripe,INO,"writeback"):append_lock_flush(INO);
    __atomic_store_n(&done_at,efs_wait_now_ms(),__ATOMIC_RELEASE);
    if(!waiter_rc){ /* what it waits for next starts from the file's progress, not from the lock wait's begin */
        struct efs_wait next; efs_wait_begin(&next);
        post_over=efs_wait_over(&next);
        if(plain) efs_qlock_unlock(&stripe); else append_unlock(INO);
    }
    if(spans) efs_rw_write_end(&span);
    (void)fuse_interrupt_end(0);
    efs_wait_scope_leave(&s);
    __atomic_store_n(&done,1,__ATOMIC_RELEASE);
    return NULL;
}

/* Another flusher of some file: its own operation, never the holder's. */
struct stored { efs_ino_t ino; int report; };
static void *flusher(void *arg){
    struct stored *x=arg;
    struct efs_wait_scope s; efs_wait_scope_enter(&s,0);
    if(x->report) report_applied(NULL,x->ino);
    else { static struct efs_conn c; (void)put_recv_reply(1,&c,x->ino,0,0,NULL,NULL,NULL); }
    efs_wait_scope_leave(&s);
    return NULL;
}
static void store(efs_ino_t ino,int report){
    struct stored x={ino,report}; pthread_t t;
    assert(!pthread_create(&t,NULL,flusher,&x)); assert(!pthread_join(t,NULL));
}

/* late-reader: the waiting write holds its span; a read() of two chunks arrives behind it with its own 16 s. */
static int reader_rc=-99, reader_done; static unsigned reader_slept; static uint64_t reader_at;
static int read_stub(efs_ino_t i,uint64_t o,size_t n,char *b,size_t *got){(void)i;(void)o;(void)b;*got=n;return 0;}
static void *reader(void *arg){
    static char buf[8192]; size_t got;
    slept_own=&reader_slept; net_dl=efs_wait_now_ms()+16000;
    reader_rc=efs_rw_read(INO,4096,0,sizeof(buf),buf,&got,read_stub);
    reader_at=efs_wait_now_ms();
    __atomic_store_n(&reader_done,1,__ATOMIC_RELEASE);
    return arg;
}
/* Another file's write comes and goes: rw_span wakes its waiters, which look at the clock. */
static void wake_reader(void){
    unsigned before=__atomic_load_n(&reader_slept,__ATOMIC_ACQUIRE);
    struct efs_rw_span other;
    assert(!efs_rw_write_begin(&other,INO+5,0,0)); efs_rw_write_end(&other);
    UNTIL(__atomic_load_n(&reader_slept,__ATOMIC_ACQUIRE)>before || __atomic_load_n(&reader_done,__ATOMIC_ACQUIRE));
}

/* Move the clock, wake the waiter, and return once it sleeps again or has ended. */
static void step(struct efs_qlock *q,uint64_t ms){
    pthread_mutex_lock(&q->mu);
    __atomic_add_fetch(&fake_now,ms,__ATOMIC_ACQ_REL);
    efs_cv_broadcast(&q->cv);
    unsigned before=SLEPT();
    pthread_mutex_unlock(&q->mu);
    UNTIL(SLEPT()>before || __atomic_load_n(&done,__ATOMIC_ACQUIRE));
}

int main(int argc,char **argv){
    assert(argc==2);
    const char *c=argv[1];
    fake_now=1000;
    if(!strcmp(c,"no-watch")) killable=0; /* close(): no watch, today's bound */
    if(!strcmp(c,"refused")) reply_status=EFS_PUT_CHUNK_BUSY;
    struct efs_wait_scope h; efs_wait_scope_enter(&h,0); /* the holder */
    struct efs_qlock *q=&stripe;
    plain=!strcmp(c,"plain-lock");
    if(plain) assert(!efs_qlock_init(&stripe) && !efs_qlock_lock(&stripe,INO,"writeback"));
    else { assert(!append_lock(INO,"pressure")); q=append_mu(INO); }
    spans=!strcmp(c,"late-reader");
    pthread_t rd;
    efs_ino_t mate=INO+1; /* another file of the same stamp slot (progress.c's FILE_STORED_N) */
    while(efs_ino_lock_slot(mate,1024)!=efs_ino_lock_slot(INO,1024)) mate++;
    pthread_t t; assert(!pthread_create(&t,NULL,waiter,NULL));
    UNTIL(SLEPT()>=1);
    /* 5 s steps to 100 s; then the holder releases. late-reader: 2 s steps, the release at 40 s. */
    const unsigned by=spans?2:5, last=spans?40:100;
    for(unsigned at=by;at<=last && !__atomic_load_n(&done,__ATOMIC_ACQUIRE);at+=by){
        if(!strcmp(c,"other-flusher")||!strcmp(c,"plain-lock")||!strcmp(c,"no-watch")||!strcmp(c,"refused")||!strcmp(c,"killed")) store(INO,0);
        if(!strcmp(c,"report-applied")) store(INO,1);
        if(!strcmp(c,"stops-at-20") && at<=25) store(INO,0); /* at 0, 5, .. 20 s */
        if(!strcmp(c,"other-file")) store(INO+1,0);
        if(!strcmp(c,"slot-mate")) store(mate,0);
        if(!strcmp(c,"holder-acks")) { static struct efs_conn x; (void)put_recv_reply(1,&x,INO,0,0,NULL,NULL,NULL); }
        if(!strcmp(c,"killed") && at==45){ /* at 40 s, past devel's 30: the kill itself wakes it */
            fuse_call_interrupted((void *)1,__atomic_load_n(&waiter_rec,__ATOMIC_ACQUIRE));
            UNTIL(__atomic_load_n(&done,__ATOMIC_ACQUIRE)); break;
        }
        if(spans) store(INO,0);
        step(q,by*1000);
        if(spans && at==20){
            assert(!pthread_create(&rd,NULL,reader,NULL));
            UNTIL(__atomic_load_n(&reader_slept,__ATOMIC_ACQUIRE)>=1 || __atomic_load_n(&reader_done,__ATOMIC_ACQUIRE));
        } else if(spans && at>20 && !__atomic_load_n(&reader_done,__ATOMIC_ACQUIRE)) wake_reader();
    }
    if(plain) efs_qlock_unlock(&stripe); else append_unlock(INO);
    assert(!pthread_join(t,NULL));
    efs_wait_scope_leave(&h);
    if(spans){
        assert(!pthread_join(rd,NULL));
        fprintf(stderr,"reader rc=%d at=%llu\n",reader_rc,(unsigned long long)(reader_at-1000));
    }
    printf("%d %llu %d\n",waiter_rc,(unsigned long long)(done_at-1000),post_over);
    return 0;
}
'''

# case: (the waiter got the lock, seconds after its wait began, what the log says of the file)
CASES = {
    'other-flusher': (True, 100, None),     # PUTs of the file acknowledged elsewhere
    'report-applied': (True, 100, None),    # its REPORT records applied elsewhere
    'holder-acks': (True, 100, None),       # the holder's own PUTs: renewed before this change too
    'no-progress': (False, 30, -1),
    'stops-at-20': (False, 50, 30000),      # the last acknowledgement at 20 s
    'other-file': (False, 30, -1),
    'slot-mate': (False, 30, -1),           # nor one that shares its stamp slot
    'plain-lock': (False, 30, None),        # a lock of no one file is not extended
    'refused': (False, 30, -1),             # BUSY replies are not progress
    'no-watch': (False, 30, 5000),          # not killable: not extended, though the file was stored 5 s ago
    'killed': (False, 40, None),            # extended, then SIGKILL at 40 s
    # a read() arriving behind the write at 20 s fails at its own 16 s; the write it waited behind then succeeds
    'late-reader': (True, 40, None),
}

with tempfile.TemporaryDirectory(prefix='efs-k347-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + sanitize_env.cflags() +
                   ['-DEFS_WAIT_HOOKS', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(root / 'src/client/progress.c'), str(root / 'src/client/rw_span.c'), str(p), '-o', str(p.with_suffix(''))], check=True)
    bad = []
    for case, (got, secs, file_ago) in CASES.items():
        r = subprocess.run([str(p.with_suffix('')), case], capture_output=True, text=True, timeout=30)
        if r.returncode:
            bad.append('%s: exit %d %s' % (case, r.returncode, r.stderr[-2000:]))
            continue
        rc, ms, post_over = (int(x) for x in r.stdout.split())
        if case == 'late-reader':
            said = [l for l in r.stderr.splitlines() if l.startswith('reader ')]
            print('late-reader    %s' % said)
            if said != ['reader rc=%d at=36000' % -8]:
                bad.append('late-reader: %s; wanted NO_QUORUM (EIO) at 36 s' % said)
        print('%-14s rc=%d after %d ms' % (case, rc, ms))
        if (rc == 0) != got or ms != secs * 1000 or (got and post_over != 0):
            bad.append('%s: rc=%d after %d ms, next wait over=%d; wanted %s after %d s'
                       % (case, rc, ms, post_over, 'the lock' if got else 'EBUSY', secs))
            continue
        if case != 'plain-lock' and 'append-held ino=6974 holder_op=pressure held_ms=' not in r.stderr:
            bad.append('%s: the release did not name the holder: %s' % (case, r.stderr))
        if file_ago is not None and ' file_ms_ago=%d\n' % file_ago not in r.stderr:
            bad.append('%s: wanted file_ms_ago=%d: %s' % (case, file_ago, r.stderr))
    assert not bad, '\n'.join(bad)
print('K347: an append-lock wait follows its file (PUT ack, REPORT applied) only while killable; '
      'silence, another file and refusals end it as before PASS')
