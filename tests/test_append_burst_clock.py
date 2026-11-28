#!/usr/bin/env python3
"""Actual append admission retains batching after slow/failed publication."""
from pathlib import Path
import os, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
source=csrc.module('efs_fuse')
def fn(name):
    start=source.index(name+'(efs_ino_t ino')
    return source[start:source.index('\n}',start)+2]
def static(head):
    start=source.index(head)
    return source[start:source.index('\n}',start)+2]
# the row's burst bookkeeping (open.c) and the caller that publishes between its two halves (append.c)
body=static('static void append_pub_start(')+'\n'+static('static struct efs_open_ref *append_pub_end(')+'\n'+fn('int efs_open_append_burst_note')+'\n'+fn('void efs_open_append_burst_begin')+'\n'+fn('void efs_open_append_burst_published')+'\n'+fn('int append_publish_burst')
if os.environ.get('EFS_APPEND_BURST_OLD_TIMING')=='1':
    # the pre-K143 clock: started by the first write and restarted at each publication
    def sub(a,b):
        global body
        assert a in body,a
        body=body.replace(a,b)
    sub('        if (!r->append_pub &&','        if (!r->append_burst_ms)\n            r->append_burst_ms = now;\n        if (!r->append_pub &&')
    sub('r->append_burst = 0;\n            r->append_burst_ms = 0;','r->append_burst = 0;\n            r->append_burst_ms = now;')
    sub('r->append_burst_ms = 0;\n            r->append_handoff_ms','r->append_burst_ms=done_ms;\n            r->append_handoff_ms')
code=r'''
#include <stdint.h>
#include <pthread.h>
#include <assert.h>
#include <stddef.h>
#define EFS_OK 0
#define EFS_ERR_BUSY -13
typedef uint64_t efs_ino_t;
struct efs_progress {int unused;};
struct efs_watch {struct efs_progress *rec;};
struct efs_cv {int unused;};
static struct efs_cv g_append_pub_cv;
static struct efs_progress *efs_wait_record(void){return NULL;}
static void efs_watch_set(struct efs_watch *w,struct efs_progress *r,struct efs_cv *c){(void)c;w->rec=r;}
static void efs_watch_drop(struct efs_watch *w){w->rec=NULL;}
static void efs_cv_broadcast(struct efs_cv *c){(void)c;}
struct efs_open_ref {efs_ino_t ino;struct efs_watch *append_pub;unsigned append_burst;
 uint64_t append_burst_ms,append_handoff_ms,append_last_ms;int alisted;struct efs_open_ref *next;};
static void append_list_push(struct efs_open_ref *r){r->alisted=1;}
static struct efs_open_ref entry={.ino=42},*g_open_refs=&entry;
static struct efs_open_ref *open_ref_find(efs_ino_t ino){for(struct efs_open_ref *r=g_open_refs;r;r=r->next)if(r->ino==ino)return r;return NULL;}
static pthread_mutex_t g_open_mu=PTHREAD_MUTEX_INITIALIZER;
static uint64_t clock_ms=100,delay;static unsigned flushes;static int result;
static uint64_t stats_now_ms(void){return clock_ms;}
static int efs_append_flush_report(const char *c,efs_ino_t ino){
 (void)c;assert(ino==42 && entry.append_pub);flushes++;clock_ms+=delay;return result;}
'''+body+r'''
/* append_publish_burst, then the reserve that follows it in the write path (append_reserve_offset) */
static int pb(efs_ino_t ino){int rc=append_publish_burst(ino);if(rc==EFS_OK)efs_open_append_burst_begin(ino,stats_now_ms());return rc;}
static void reset(void){entry=(struct efs_open_ref){.ino=42};clock_ms=100;delay=0;flushes=0;result=0;}
int main(void){
 reset();delay=1200;
 for(unsigned i=0;i<32;i++)assert(pb(42)==0 && !flushes);
 assert(pb(42)==0 && flushes==1);
 assert(clock_ms==1300 && entry.append_handoff_ms==1400 && entry.append_burst==1);
 assert(pb(42)==0 && flushes==1 && entry.append_burst==2);
 for(unsigned i=0;i<30;i++)assert(pb(42)==0 && flushes==1);
 assert(entry.append_burst==32);
 assert(pb(42)==0 && flushes==2);
 reset();assert(!pb(42));clock_ms+=1000;delay=1500;
 assert(!pb(42) && flushes==1 && clock_ms==2600);
 assert(!pb(42) && flushes==1);
 clock_ms+=999;assert(!pb(42) && flushes==1);
 clock_ms++;assert(!pb(42) && flushes==2);
 reset();for(unsigned i=0;i<32;i++)assert(!pb(42));result=EFS_ERR_BUSY;
 assert(pb(42)==EFS_ERR_BUSY && flushes==1 && entry.append_burst==32 && !entry.append_pub);
 assert(pb(42)==EFS_ERR_BUSY && flushes==2 && entry.append_burst==32);
 result=0;delay=1200;assert(!pb(42) && flushes==3 && entry.append_burst==1);
 assert(!pb(42) && flushes==3);
 /* K143: a write queued for the file (its reserve returns after 5 s) has not used its second */
 reset();assert(!append_publish_burst(42));clock_ms+=5000;efs_open_append_burst_begin(42,clock_ms);
 assert(!pb(42) && !flushes);clock_ms+=999;assert(!pb(42) && !flushes);clock_ms++;assert(!pb(42) && flushes==1);
 struct efs_watch other={0};
 reset();entry.append_pub=&other;assert(!pb(42) && !flushes);
 entry.append_pub=NULL;assert(!pb(99) && !flushes);
 return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-burst-clock-') as temp:
    path=Path(temp)/'test.c';path.write_text(code)
    subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror',str(path),'-o',str(path.with_suffix(''))],check=True)
    subprocess.run([str(path.with_suffix(''))],check=True,timeout=5)
print('append admission: slow publication preserves 32-write/one-second batching; failed drain must retry PASS')
