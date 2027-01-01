#!/usr/bin/env python3
"""Execute production nested rename retries under one monotonic deadline."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/ops.c').read_text()
a=s.index('int efs_client_rename_at(');a=s.index('    struct timespec ts;',a)
b=s.index('    efs_client_rpc_set_deadline_ms(previous);',a)+len('    efs_client_rpc_set_deadline_ms(previous);')
observe=s[s.index('static int victim_observe('):s.index('int efs_client_rename_at(')]
code=r'''
#include <efs/common.h>
#include "efs/protocol.h"
#include <string.h>
#include <assert.h>
#include <stdint.h>
#include <time.h>
static uint64_t stamp,deadline;static int calls,succeed;
#include <sys/stat.h>
#include <pthread.h>
static struct {int export_id;struct efs_export export;pthread_mutex_t idx_mu;} g_client={.idx_mu=PTHREAD_MUTEX_INITIALIZER};
static int local_result,known,lookups,scenario;
static void efs_client_lock_dir(efs_ino_t p){(void)p;}
static void efs_client_unlock_dir(efs_ino_t p){(void)p;}
int efs_export_lookup(struct efs_export *e,efs_ino_t p,const char *n,struct efs_inode *li){
 (void)e;(void)p;(void)n;li->ino=77;li->mode=S_IFREG;return local_result;
}
static int efs_client_victim_known(efs_ino_t i,int reg,struct efs_victim *v){
 assert(reg && i==77);v->ino=77;return known;
}
static int efs_client_victim_lookup(efs_ino_t p,const char *n,struct efs_victim *v){
 (void)p;(void)n;lookups++;memset(v,0,sizeof(*v));v->ino=99;return EFS_OK;
}
''' + observe + r'''
static int fake_clock(int clock,struct timespec *ts){(void)clock;ts->tv_sec=stamp/1000;ts->tv_nsec=stamp%1000*1000000;return 0;}
#define clock_gettime fake_clock
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_rpc_past_deadline(void){return deadline&&stamp>=deadline;}
static int efs_client_rpc_rename_at(int e,efs_ino_t o,const char *n,efs_ino_t p,const char *m,const struct efs_victim *v,void *out){(void)v;
 (void)e;(void)o;(void)n;(void)p;(void)m;(void)out;calls++;stamp+=2000;
 if(scenario){
   if(scenario==1 || (scenario==2 && calls==1) || scenario==3){
     struct efs_victim zero={0}; assert(!memcmp(v,&zero,sizeof(zero)));
   }else if(scenario==4){assert(v->ino==77);}
   else assert(v->ino==99);
   if(calls==1 && scenario==2)return EFS_ERR_STALE;
   if(calls==1 && scenario==3)return EFS_ERR_NET;
   return EFS_OK;
 }
 return succeed&&calls==2?EFS_OK:EFS_ERR_BUSY;
}
static int usleep(unsigned n){stamp+=n/1000;return 0;}
static int run(void){int rc=EFS_ERR_BUSY,t,out;efs_ino_t old_parent=1,new_parent=scenario && scenario!=5?1:2;const char *old_name="a",*new_name="b";
'''+s[a:b]+r'''
 return rc;
}
int main(void){
 stamp=1000;deadline=0;calls=0;assert(run()==EFS_ERR_BUSY&&calls==4&&deadline==0&&stamp<10000);
 stamp=1000;deadline=3500;calls=0;assert(run()==EFS_ERR_BUSY&&calls==2&&deadline==3500);
 stamp=1000;deadline=500;calls=0;assert(run()==EFS_ERR_BUSY&&calls==0&&deadline==500);
 stamp=1000;deadline=0;calls=0;succeed=1;assert(run()==EFS_OK&&calls==2&&deadline==0);
 /* Same directory miss, moved destination, ambiguous retry, known
  * victim, different parents, no usable tuple and a local lookup error. */
 for(scenario=1;scenario<=7;scenario++){
    calls=lookups=0; known=scenario==4;
    local_result=scenario==4||scenario==6?EFS_OK:scenario==7?EFS_ERR_INVAL:EFS_ERR_NOT_FOUND;
    assert(run()==EFS_OK && calls==1+(scenario==2||scenario==3));
    assert(lookups==(scenario==2||scenario>=5));
 }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-rename-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-pthread','-O2','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('rename budget: nested BUSY bounded, tighter/expired caller deadline preserved, transient success PASS')
