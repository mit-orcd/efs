#!/usr/bin/env python3
"""Exercise production REPORT admission/accounting with deterministic drain outcomes."""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
w=(root/'src/client/write.c').read_text()
def function(name):
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',w,re.M)
    return w[m.start():w.index('\n}',m.end())+2]
def structure(name):
    a=w.index('struct '+name+' {'); return w[a:w.index('\n};',a)+3]
a=w.index('#define REPORT_PRESSURE_RECORD_BYTES')
b=w.index('\nint efs_client_ino_is_dirty(',a)
source=r'''
#include "client_internal.h"
#include "progress.h"
static __attribute__((unused)) void efs_setting_u64(const char *n, unsigned long long v) { (void)n; (void)v; }
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
struct efs_client g_client;
#define IDIRTY_BUCKETS 4096
'''+structure('ino_dirty')+r'''
static struct ino_dirty *g_idirty[IDIRTY_BUCKETS];
static __thread uint64_t deadline;
static int drain_mode, kicks;
void efs_client_ensure_dir_locks(void) {}
void efs_client_put_settle_kick(void) {}
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
void efs_client_rpc_last_answer(uint32_t *n, uint32_t *s) { *n = 0; *s = 0; } /* K237 */
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
static int dirty_set_has(uint64_t *keys,uint64_t mask,efs_ino_t ino){(void)keys;(void)mask;(void)ino;return 0;}
static struct ino_dirty *idirty_find(efs_ino_t ino); /* the slots' missed asks */
static void meta_flush_queue(efs_ino_t ino,unsigned delay){(void)ino;(void)delay;}
'''+w[w.index('#define PUB_SLOTS'):w.index('/* ---- end of the publication slots ---- */')]+w[a:b]+'\n'+structure('dirty_snap')+r'''
static struct ino_dirty restored;
void efs_client_mark_ino_dirty(efs_ino_t ino) {
    restored.ino=ino; restored.ino_marked=1;
    g_client.dirty_ino_count=1; g_idirty[ino%IDIRTY_BUCKETS]=&restored;
}
void efs_client_mark_chunk_dirty(efs_ino_t ino, uint32_t ci) {
    (void)ci; restored.ino=ino; restored.chunk_count=1;
    g_client.dirty_chunk_count=1; g_idirty[ino%IDIRTY_BUCKETS]=&restored;
}
'''+function('idirty_find')+'\n'+function('dirty_snap_remark_locked')+r'''
static void meta_flush_enqueue(efs_ino_t ino) {
    (void)ino;
    pthread_mutex_lock(&g_client.dirty_mu);
    ++kicks;
    if (drain_mode == 1) { /* Detach is not an acknowledgement. */
        pub_slots[0].used=1;
        pub_slots[0].pressure_records=g_client.dirty_ino_count;
        pub_slots[0].since_ms=report_clock_ms()-100;
        g_client.dirty_ino_count=0;
        drain_mode=0;
    } else if (drain_mode == 2) {
        g_client.dirty_ino_count=0;
        pthread_mutex_unlock(&g_client.dirty_mu);
        pub_release(0);
        return;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
}
static void meta_flush_enqueue_in(efs_ino_t ino, unsigned delay_ms) {
    if (!delay_ms) {
        assert(!ino);
        meta_flush_enqueue(ino);
    }
}
uint64_t efs_client_rpc_resolve_budget_ms(void) { return 8000; }
int efs_client_rpc_past_deadline(void) { return deadline && report_clock_ms()>=deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t value) { deadline=value; }
static __attribute__((unused)) uint64_t efs_client_put_refused(void){return 0;}
static __attribute__((unused)) int efs_client_put_cluster_full(void){return 0;}
static __attribute__((unused)) int efs_client_put_full_since(uint64_t mark){(void)mark;return 0;}
int efs_client_session_fenced(void){return 0;}
static int report_dirty_ino_run(efs_ino_t ino, int sync, uint64_t end, int *resolved,
                                struct efs_wait *applied) {
    (void)applied;
    (void)end;*resolved=0;
    (void)ino;
    assert(!sync || (deadline && deadline<=report_clock_ms()+8000));
    return EFS_ERR_BUSY;
}
/* W77: a held-back unit (AGAIN) is waited for; not exercised here. */
static int unit_wait_idle(efs_ino_t ino) { (void)ino; return EFS_OK; }
struct unit_gate{int up;};
static __thread struct unit_gate *t_unit_gate;
static __thread __attribute__((unused)) uint32_t t_run_progress;
static __thread __attribute__((unused)) int t_shape_capped;
static uint32_t t_report_unsized;
static void report_refused_end(efs_ino_t ino, int rc, int foreground) { (void)ino; (void)rc; (void)foreground; } /* D86: the discard, not under test here */
static void unit_gate_raise(struct unit_gate *g,uint64_t i){(void)i;g->up=1;}
static void unit_gate_drop(struct unit_gate *g){g->up=0;(void)t_unit_gate;}
int efs_dcache_flush_ino(efs_ino_t ino) { (void)ino; return EFS_OK; }
int efs_dcache_flush_all(void) { return EFS_OK; }
static __attribute__((unused)) uint64_t unit_change_gen(void){return 0;} /* K237 */
static __attribute__((unused)) int unit_wait_change(uint64_t seen,struct efs_wait *w,int *slept){(void)seen;(void)w;*slept=0;return EFS_OK;}
'''+(function('own_wait_expired')+'\n' if 'static int own_wait_expired(struct efs_wait *own)\n{' in w else '')+(function('report_dirty_ino_complete')+'\n' if 'static int report_dirty_ino_complete(' in w else '')+function('efs_client_report_dirty_ino')+r'''
static void *request(void *arg) {
    (void)arg;
    assert(efs_client_report_admit(2)==EFS_OK);
    struct efs_report_pressure s;
    efs_client_report_pressure_stats(&s);
    assert(s.reserved_records+s.pending_records<=8);
    usleep(1000);
    efs_client_report_unreserve();
    return NULL;
}
int main(void) {
    assert(!pthread_mutex_init(&g_client.dirty_mu,NULL));
    report_limit_records=8; report_limit_bytes=16384; report_admit_ms=40; /* A8: test hook, built in 8192/16 MiB/8000 */
    g_client.meta_batch=1;
    assert(efs_client_report_admit(9)==EFS_ERR_BUSY);
    assert(!report_reserved);
    /* A snapshot in flight stays charged; failed draining changes no marks. */
    g_client.dirty_ino_count=7; drain_mode=1;
    uint64_t start=report_clock_ms();
    assert(efs_client_report_admit(2)==EFS_ERR_BUSY);
    assert(report_clock_ms()-start<250);
    struct efs_report_pressure s;
    efs_client_report_pressure_stats(&s);
    assert(s.pending_records==7 && s.inflight_records==7 &&
           s.pending_bytes==14336 && s.oldest_ms>=100 && !s.reserved_records &&
           s.admission_waits==1 && s.admission_timeouts==1);
    /* Only successful completion releases detached records. */
    drain_mode=2;
    assert(efs_client_report_admit(2)==EFS_OK);
    assert(report_reserved==2);
    efs_client_report_unreserve();
    assert(!report_reserved);
    /* Existing request deadlines take precedence over the admission budget. */
    drain_mode=0; g_client.dirty_ino_count=8;
    deadline=report_clock_ms()-1;
    assert(efs_client_report_admit(1)==EFS_ERR_BUSY);
    assert(g_client.dirty_ino_count==8 && !report_reserved);
    deadline=0; g_client.dirty_ino_count=0;
    assert(efs_client_report_dirty_ino(1,1)==EFS_ERR_BUSY && deadline==0);
    deadline=report_clock_ms()+500;
    uint64_t saved=deadline;
    assert(efs_client_report_dirty_ino(1,1)==EFS_ERR_BUSY && deadline==saved);
    deadline=0;
    /* Byte limit can be tighter than the record limit. */
    report_limit_bytes=2048;
    assert(efs_client_report_admit(2)==EFS_ERR_BUSY);
    report_limit_bytes=16384;
    pthread_t t[16]; drain_mode=2;
    for(int i=0;i<16;++i) assert(!pthread_create(&t[i],NULL,request,NULL));
    for(int i=0;i<16;++i) assert(!pthread_join(t[i],NULL));
    assert(!report_reserved);
    /* Live chunk marks include their companion inode payload. */
    g_client.dirty_ino_count=1; g_client.dirty_chunk_count=2;
    efs_client_report_pressure_stats(&s);
    assert(s.pending_records==5 && s.pending_bytes==10240);
    uint64_t keys[2]={0,9};
    efs_ino_t inos[1]={9}; uint32_t indices[1]={0};
    struct dirty_snap ds={.ino_keys=keys,.ino_mask=1,.chunk_inos=inos,
        .chunk_idxs=indices,.chunk_count=1,.since_ms=report_clock_ms()-1000};
    restored.since_ms=report_clock_ms();
    pub_slots[0].used=1; pub_slots[0].pressure_records=3;
    dirty_snap_remark_locked(&ds); /* Actual failed REPORT restore path. */
    assert(pub_failed_n==1 && pub_failed[0]==9); /* K171: kept for a REPORT that works to ask */
    pub_release(0);
    efs_client_report_pressure_stats(&s);
    assert(s.pending_records==3 && !s.inflight_records && s.oldest_ms>=1000);
    /* A file with only chunk marks is kept too. */
    uint64_t nokeys[2]={0,0}; efs_ino_t only[1]={11};
    struct dirty_snap chunks={.ino_keys=nokeys,.ino_mask=1,.chunk_inos=only,
        .chunk_idxs=indices,.chunk_count=1,.since_ms=report_clock_ms()};
    pub_failed_n=0; dirty_snap_remark_locked(&chunks);
    assert(pub_failed_n==1 && pub_failed[0]==11);
    g_client.meta_batch=0;
    assert(efs_client_report_admit(1000)==EFS_OK && !report_reserved);
    puts("REPORT pressure: live/inflight accounting, limits, bounded timeout, drain and concurrency PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-pressure-') as directory:
    p=Path(directory)/'test.c';p.write_text(source)
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client')]
    cmd+=shlex.split(os.environ.get('REPORT_TEST_CFLAGS',''))+[str(root/'src/client/progress.c')]
    subprocess.run(cmd+[str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
