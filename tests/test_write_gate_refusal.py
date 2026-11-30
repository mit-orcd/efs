#!/usr/bin/env python3
"""Real acceptance gate/wrappers and both FUSE stores: exact refused-prefix contract.
Only the clock, receive copy and storage backend are modeled. No daemon or mount.
"""
from pathlib import Path
import os,re,resource,shlex,subprocess,tempfile
from sanitize_env import cflags,wrap,timeout
root=Path(os.environ.get('EFS_GATE_SOURCE_ROOT',Path(__file__).resolve().parents[1]))
client=(root/'src/client/write.c').read_text()
fuse=(root/'src/client/efs_fuse/write.c').read_text()
def fn(source,name):
    m=re.search(r'^(?:static )?(?:int|void|uint64_t) '+name+r'\([^;]+?\)\n\{',source,re.M)
    assert m,name
    i=source.index('{',m.start());depth=1;j=i+1
    while depth:depth+={'{':1,'}':-1}.get(source[j],0);j+=1
    return source[m.start():j]+'\n'
pre=r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <pthread.h>
#include <time.h>
#include "progress.h"
struct fuse_bufvec {size_t size,cursor;struct {void *mem;} buf[1];};
#define FUSE_BUFVEC_INIT(n) {.size=(n),.cursor=0,.buf={{NULL}}}
#define FUSE_BUF_NO_SPLICE 0
static int mode,allocs,frees,copies,stores,patches,wbs,unpins,unlocks;
static uint64_t clock_ms=1000,deadline=1001;
static size_t accepted,logical_size;static unsigned published;
static unsigned char payload[64],retained[64];
static uint32_t fuse_chunk_size(void){return 16;}
static void *append_mu(efs_ino_t i){assert(i==42);return NULL;}
static void efs_buf_pressure_unlock(void *m){(void)m;unlocks++;}
static void efs_client_stage_unpin(efs_ino_t i){assert(i==42);unpins++;}
static void *efs_buf_alloc(size_t n){allocs++;return malloc(n);}
static void efs_buf_free(void *p,size_t n){(void)n;frees++;free(p);}
static char *bounce_alloc(size_t n,size_t *cap){allocs++;*cap=n;return malloc(n);}
static void bounce_release(void *p,size_t n){(void)n;frees++;free(p);}
static ssize_t fuse_buf_copy(struct fuse_bufvec *d,struct fuse_bufvec *s,int flags){
    (void)flags;copies++;
    if((mode==1||mode==5)&&copies==1)clock_ms=deadline;
    if((mode==2||mode==6||mode==8)&&copies==2)clock_ms=deadline;
    if(mode==4){clock_ms=deadline;return -EIO;}
    assert(s->cursor+d->size<=sizeof(payload));
    memcpy(d->buf[0].mem,payload+s->cursor,d->size);s->cursor+=d->size;
    return (ssize_t)d->size;
}
static int efs_wb_enqueue_owned(efs_ino_t i,uint64_t p,size_t n,char *b,char *base,size_t cap){
    (void)i;(void)p;(void)base;(void)cap;wbs++;bounce_release(b,n);return -9;
}
static int fuse_stat_errno(int rc){assert(rc==-9);return -EIO;}
static void efs_dcache_maybe_reclaim(void){}
static void efs_fuse_log_err(const char *op,int rc,efs_ino_t i,uint64_t pos,size_t size,const char *path){
    (void)op;(void)rc;(void)i;(void)pos;(void)size;(void)path;
}
static int efs_wb_sync_ino(efs_ino_t ino){(void)ino;return 0;}
struct {pthread_mutex_t dirty_mu;int meta_flush_started;} g_client={.dirty_mu=PTHREAD_MUTEX_INITIALIZER};
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
/* progress.c's clocks; no mode here sleeps. */
uint64_t efs_wait_now_ms(void){return clock_ms;}
int efs_wait_sleep(pthread_cond_t *cv,pthread_mutex_t *mu,uint64_t until){(void)cv;(void)mu;(void)until;assert(0);return 0;}
uint64_t efs_net_deadline_ms(void){return deadline;}
static int dirty_set_has(uint64_t *keys,uint64_t mask,efs_ino_t ino){(void)keys;(void)mask;(void)ino;return 0;}
static void *idirty_find(efs_ino_t ino){(void)ino;return NULL;} /* the slots' missed asks: no flush pool here */
static void meta_flush_queue(efs_ino_t ino,unsigned delay){(void)ino;(void)delay;}
static void meta_flush_enqueue(efs_ino_t ino){assert(ino==42);published++;}
static void accept(uint64_t pos,const uint8_t *p,size_t len){
    assert(pos+len<=sizeof(retained));memcpy(retained+pos,p,len);accepted+=len;logical_size=pos+len;
}
static int dcache_store_full_owned_run(efs_ino_t ino,uint32_t ci,uint8_t *chunk,uint32_t cs){
    assert(ino==42);stores++;
    if(mode==7){clock_ms=deadline;return -1;}
    if(mode==3||mode==8||mode==9||mode==12)return -1;
    accept((uint64_t)ci*cs,chunk,cs);efs_buf_free(chunk,cs);return 0;
}
static int dcache_try_patch_run(efs_ino_t ino,uint64_t pos,uint32_t len,const uint8_t *src){
    assert(ino==42);patches++;
    if(mode==3)return -1;
    /* Generic inner partial failure is NOT a no-acceptance gate refusal. */
    if(mode==12&&patches==2){accept(pos,src,5);return -1;}
    accept(pos,src,len);return 0;
}
static int dcache_try_patch_sparse_run(efs_ino_t i,uint64_t p,uint32_t n,const uint8_t *b){return dcache_try_patch_run(i,p,n,b);}
'''
code=pre+client[client.index('#define PUB_SLOTS'):client.index('/* ---- end of the publication slots ---- */')]
for name in ('pub_wait_end_ms','write_accept_begin','write_accept_end','efs_dcache_store_full_owned','efs_dcache_try_patch','efs_dcache_try_patch_sparse'):
    code+=fn(client,name)
code+=fn(fuse,'efs_fuse_write_store')+fn(fuse,'efs_fuse_write_buf_store')
code+=r'''
int main(int argc,char **argv){
    assert(argc==3);mode=atoi(argv[1]);int append=atoi(argv[2]);
    for(unsigned i=0;i<sizeof(payload);i++)payload[i]=(unsigned char)(i+1);
    size_t size=mode==5?10:mode==6?26:mode==8||mode==9||mode==12?37:32;
    off_t offset=mode==5?1:0;struct fuse_bufvec input=FUSE_BUFVEC_INIT(size);
    if(mode==10)clock_ms=deadline;
    int rc=mode==10||mode==11?efs_fuse_write_store(NULL,(const char *)payload,size,offset,42,append):
        efs_fuse_write_buf_store(&input,size,offset,42,append);
    int live=0;for(int i=0;i<PUB_SLOTS;i++)live+=pub_slots[i].used;
    assert(live==0&&allocs==frees&&unpins==append&&unlocks==append);
    int append_fallback=append&&(mode==5||mode==6||mode==8||mode==10);
    assert(wbs==(mode==12||append_fallback));
    if(mode==0||mode==9||mode==11)assert(rc==(int)size&&accepted==size);
    if(mode==1||mode==5||mode==7||mode==10){assert(rc==(append?-EIO:-EAGAIN)&&accepted==0&&patches==0);}
    if(mode==2||mode==6||mode==8){assert(rc==(append?-EIO:16)&&accepted==16&&copies==2);}
    if(mode==3)assert(rc==-EIO&&accepted==0&&stores==1&&patches==1&&clock_ms<deadline);
    if(mode==4)assert(rc==-EIO&&accepted==0&&stores==0&&patches==0&&clock_ms==deadline);
    if(mode==12)assert(rc==-EIO&&accepted==21&&wbs==1);
    assert(logical_size==(accepted?(size_t)offset+accepted:0));
    assert(memcmp(retained+offset,payload,accepted)==0);
    for(size_t i=(size_t)offset+accepted;i<sizeof(retained);i++)assert(retained[i]==0);
    if(rc>0)assert((size_t)rc==accepted);
    printf("mode=%d append=%d rc=%d accepted=%zu copies=%d allocs=%d frees=%d stores=%d patches=%d wbs=%d unpins=%d unlocks=%d EOF=%zu\n",mode,append,rc,accepted,copies,allocs,frees,stores,patches,wbs,unpins,unlocks,logical_size);
    return 0;
}
'''
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
with tempfile.TemporaryDirectory(prefix='efs-write-gate-') as tmp:
    p=Path(tmp)/'gate.c';binary=p.with_suffix('')
    cc=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function','-pthread','-I'+str(root/'include'),
        '-I'+str(root/'src/client'),'-DEFS_WAIT_HOOKS']+cflags()+[str(p),str(root/'src/client/progress.c'),'-o',str(binary)]
    p.write_text(code);subprocess.run(cc,check=True)
    parity=os.environ.get('EFS_GATE_APPEND_ONLY')=='1'
    for mode in range(13):
        for append in ((1,) if parity else (0,1)):
            result=subprocess.run(wrap()+[str(binary),str(mode),str(append)],check=True,capture_output=True,text=True,timeout=timeout(5))
            if parity:print(result.stdout,end='')
    if parity:raise SystemExit(0)
    # Restore the lossy wrappers: the exact no-acceptance oracle must reject it.
    old=code.replace('if (slot < 0)\n        return slot;','if (slot < 0)\n        return -1;')
    assert old!=code;p.write_text(old);subprocess.run(cc,check=True)
    failed=subprocess.run(wrap()+[str(binary),'1','0'],capture_output=True,text=True,timeout=timeout(5))
    assert failed.returncode!=0 and 'rc==(append?-EIO:-EAGAIN)' in failed.stderr,failed.stderr
print('write gate refusal: 26 production-path controls, exact prefixes/bytes/EOF, real errors, nonappend fix/append baseline parity; lossy-wrapper negative control rejected PASS')
