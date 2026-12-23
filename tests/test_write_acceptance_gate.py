#!/usr/bin/env python3
"""Run actual write acceptance and REPORT exclusion through an early reclaim."""
from pathlib import Path
import os,re,resource,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/write.c').read_text()
def function(name):
 m=re.search(r'^(?:static )?(?:int|void|uint64_t) '+name+r'\([^;]+?\)\n\{',s,re.M)
 assert m,name
 return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#include <unistd.h>
#include "progress.h"
struct {pthread_mutex_t dirty_mu;int meta_flush_started;} g_client={.dirty_mu=PTHREAD_MUTEX_INITIALIZER};
static uint64_t outer,logical_size,server_size;
static int bodies,published,fail_second;
static uint64_t report_clock_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
static uint64_t efs_client_rpc_deadline_ms(void){return outer;}
uint64_t efs_net_deadline_ms(void){return outer;} /* progress.c */
static int dirty_set_has(uint64_t *keys,uint64_t mask,efs_ino_t ino){return keys&&mask==0&&keys[0]==ino;}
static void *idirty_find(efs_ino_t ino){(void)ino;return NULL;} /* the slots' missed asks: no flush pool here */
static void meta_flush_queue(efs_ino_t ino,unsigned delay){(void)ino;(void)delay;}
static void meta_flush_enqueue(efs_ino_t ino){assert(ino==42);published++;server_size=logical_size;}
static int efs_wb_inode_stalled(efs_ino_t i){(void)i;return 0;}
static void write_accept_end(int slot);
'''+s[s.index('#define PUB_SLOTS'):s.index('/* ---- end of the publication slots ---- */')]+'\n'+function('pub_wait_end_ms')+'\n'+function('write_accept_begin')+'\n'+function('write_accept_end')+r'''
static uint32_t data_chunk_size(void){return 131072;}
static int efs_write_extent_valid(uint64_t off,uint32_t len,uint32_t cs){return cs&&len&&off<=UINT64_MAX-len?0:-1;}
static void dcache_note_size(efs_ino_t ino,uint64_t end){assert(ino==42);if(end>logical_size)logical_size=end;}
static int accept_body(efs_ino_t ino,uint32_t ci,uint32_t n){
 assert(ino==42&&n);if(fail_second&&ci==1)return -1;
 bodies++;
 /* A reclaim flush finishes before the writer publishes its exact EOF.
  * The production snapshot skips pub_has_locked inodes. The old ordering
  * would carry a size-zero chunk and the server would infer 128 KiB. */
 pthread_mutex_lock(&g_client.dirty_mu);
 if(!pub_has_locked(ino))server_size=logical_size?logical_size:131072;
 pthread_mutex_unlock(&g_client.dirty_mu);
 assert(server_size==0);
 return 0;
}
static int dcache_store_full_chunk(efs_ino_t ino,uint32_t ci,const uint8_t *p,uint32_t n){(void)p;return accept_body(ino,ci,n);}
static int dcache_patch(efs_ino_t ino,uint32_t ci,uint32_t off,const uint8_t *p,uint32_t n){(void)off;(void)p;return accept_body(ino,ci,n);}
static int dcache_load_and_patch(efs_ino_t ino,uint32_t ci,uint32_t off,const uint8_t *p,uint32_t n,uint32_t cs){(void)ino;(void)ci;(void)off;(void)p;(void)n;(void)cs;return fail_second==2?-ENOMEM:-1;}
'''+function('dcache_try_patch_run')+'\n'+function('efs_dcache_try_patch')+r'''
int main(void){
 uint8_t payload[512]={1};assert(!efs_dcache_try_patch(42,0,512,payload));
 assert(bodies==1&&logical_size==512&&server_size==512&&published==1);
 logical_size=server_size=0;
 int first=write_accept_begin(42),second=write_accept_begin(42);
 assert(first>=0&&second==first&&pub_slots[first].acceptors==2);
 write_accept_end(first);assert(pub_has_locked(42)&&pub_slots[first].acceptors==1);
 logical_size=512;write_accept_end(second);assert(!pub_has_locked(42)&&server_size==512);
 logical_size=server_size=0;fail_second=1;
 assert(efs_dcache_try_patch(42,131056,32,payload)==-1);
 assert(logical_size==131072&&server_size==131072&&!pub_has_locked(42));
 /* K474: no record for the second chunk: the first is stored, so the answer is its count, not -ENOMEM */
 logical_size=server_size=0;fail_second=2;
 assert(efs_dcache_try_patch(42,131056,32,payload)==16&&logical_size==131072&&!pub_has_locked(42));
 assert(efs_dcache_try_patch(42,131072,32,payload)==-ENOMEM);fail_second=1;
 int previous=bodies;outer=report_clock_ms()-1;
 assert(efs_dcache_try_patch(42,0,512,payload)==-EAGAIN&&bodies==previous&&!pub_has_locked(42));outer=0;
 int slots[PUB_SLOTS];pthread_mutex_lock(&g_client.dirty_mu);
 for(int i=0;i<PUB_SLOTS;i++){slots[i]=pub_take_locked(100+i,NULL,0);assert(slots[i]>=0);}
 pthread_mutex_unlock(&g_client.dirty_mu);outer=report_clock_ms()+5;
 assert(write_accept_begin(42)<0);outer=0;
 for(int i=0;i<PUB_SLOTS;i++)pub_slots[slots[i]]=(struct pub_slot){0};
 /* K459: what ending a lost byte inside a REPORT may rely on. A file's own REPORT keeps a new write() out. */
 pthread_mutex_lock(&g_client.dirty_mu);int own=pub_get_locked(42,1,0);pthread_mutex_unlock(&g_client.dirty_mu);
 assert(own>=0);outer=report_clock_ms()+5;assert(write_accept_begin(42)<0);outer=0;
 pthread_mutex_lock(&g_client.dirty_mu);pub_free_locked(own);pthread_mutex_unlock(&g_client.dirty_mu);
 /* A whole-set REPORT does not: it starts beside a write() already inside, and a second write() still joins that one. */
 uint64_t key=42;int inside=write_accept_begin(42);assert(inside>=0);
 pthread_mutex_lock(&g_client.dirty_mu);int set=pub_get_locked(0,1,0);assert(set>=0);pub_slots[set].keys=&key;
 pthread_mutex_unlock(&g_client.dirty_mu);
 int joined=write_accept_begin(42);assert(joined==inside&&pub_slots[inside].acceptors==2);
 write_accept_end(joined);write_accept_end(inside);
 outer=report_clock_ms()+5;assert(write_accept_begin(42)<0);outer=0; /* once none is inside, the set keeps them out */
 pthread_mutex_lock(&g_client.dirty_mu);pub_free_locked(set);pthread_mutex_unlock(&g_client.dirty_mu);
 puts("write acceptance: early reclaim excludes REPORT until exact EOF, shared writers, partial failure and bounded admission PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-acceptance-') as d:
 p=Path(d)/'test.c';p.write_text(code)
 cc=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),
     str(p),str(root/'src/client/progress.c'),'-o',str(p.with_suffix(''))]
 subprocess.run(cc,check=True);subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)
 legacy=code.replace('return pub_slots[i].used && (','return pub_slots[i].used && !pub_slots[i].acceptors && (')
 assert legacy!=code;p.write_text(legacy);subprocess.run(cc,check=True)
 resource.setrlimit(resource.RLIMIT_CORE,(0,0))
 rejected=subprocess.run([str(p.with_suffix(''))],capture_output=True,timeout=15)
 assert rejected.returncode!=0 and b'server_size' in rejected.stderr,'early REPORT must fail the exact EOF oracle'
 print('early size-zero REPORT negative control rejected PASS')
