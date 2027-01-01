#!/usr/bin/env python3
"""Production inode adoption keeps local EOF, never cached security/namespace.

Adapters model the table and RPC boundary. Live two-mount tests cover the full
permission path. A SOURCE file argument makes the same assertions a base control.
"""
from pathlib import Path
import argparse, os, shlex, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--source',type=Path,default=root/'src/client/ops.c');ap.add_argument('--case',choices=('overlay','mutations','unlink','setid','all'),default='all');args=ap.parse_args()
s=args.source.read_text()
def fn(signature):
    start=s.index(signature)
    return s[start:s.index('\n}',start)+2]
code=r'''
#include "efs/metadata.h"
#include "efs/protocol.h"
#include <stdlib.h>
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
static struct {struct efs_export export;pthread_mutex_t idx_mu;unsigned export_id;int last_err;} g_client={.idx_mu=PTHREAD_MUTEX_INITIALIZER};
static struct efs_inode staged,reply;
static int present,dirty,pinned,rpc_rc,pulls,drops,calls,race_after_miss;
static void efs_client_stage_touch(efs_ino_t ino){(void)ino;}
static void efs_client_row_floor_raise(efs_ino_t ino){(void)ino;}
uint64_t efs_export_chunk_rows_left(void){return 0;}
static void efs_client_map_opened(efs_ino_t ino){(void)ino;}
static void efs_client_lock_dir(efs_ino_t ino){(void)ino;}
static void efs_client_unlock_dir(efs_ino_t ino){(void)ino;}
int efs_export_get_inode(struct efs_export *e,efs_ino_t ino,struct efs_inode *out){(void)e;(void)ino;if(!present){if(race_after_miss){race_after_miss=0;present=1;}return EFS_ERR_NOT_FOUND;}*out=staged;return 0;}
int efs_export_upsert_inode(struct efs_export *e,const struct efs_inode *in){(void)e;staged=*in;present=1;return 0;}
static int efs_client_ino_has_unpublished_data(efs_ino_t ino){(void)ino;return dirty;}
static uint64_t efs_client_ino_written_end(efs_ino_t ino,uint64_t a,uint64_t u){(void)ino;(void)a;(void)u;return UINT64_MAX;} /* K188: all cached bytes are own */
static int efs_client_mtime_is_pinned(efs_ino_t ino){(void)ino;return pinned;}
static void pull_file_layout(const struct efs_inode *in){(void)in;pulls++;}
static void invalidate_file_layout(const struct efs_inode *in,int drop){(void)in;drops+=drop;}
static int efs_client_rpc_getattr(unsigned ex,efs_ino_t ino,struct efs_inode *out){(void)ex;(void)ino;calls++;*out=reply;return rpc_rc;}
static int asked_n;static uint64_t map_fresh_now_us(void){return 1;}static void size_asked(efs_ino_t ino,uint64_t us){(void)ino;(void)us;asked_n++;} /* K187 */
int efs_client_stat_local(efs_ino_t ino,struct efs_inode *out);
int efs_client_stat_refresh(efs_ino_t ino,struct efs_inode *out);
void efs_client_adopt_lookup(const struct efs_inode *in,struct efs_inode *out);
static int mutations;
/* The local table's setters, for the production setattr_rpc_dual_apply. */
int efs_export_set_mode(struct efs_export *e,efs_ino_t ino,uint32_t mode){(void)e;(void)ino;staged.mode=(staged.mode&S_IFMT)|(mode&~(uint32_t)S_IFMT);return 0;}
int efs_export_set_owner(struct efs_export *e,efs_ino_t ino,uid_t u,gid_t g){(void)e;(void)ino;(void)u;(void)g;return 0;}
int efs_export_set_mtime_ns(struct efs_export *e,efs_ino_t ino,uint64_t t,uint32_t n){(void)e;(void)ino;staged.mtime=t;staged.mtime_nsec=n;return 0;}
int efs_export_set_atime(struct efs_export *e,efs_ino_t ino,uint64_t t,uint32_t n){(void)e;(void)ino;staged.atime=t;staged.atime_nsec=n;return 0;}
static void efs_client_mtime_pin(efs_ino_t ino){(void)ino;}
/* A mode another reply brings into the held row while a SETATTR is out. */
static uint32_t in_flight;
static int efs_client_report_dirty_ino(efs_ino_t ino,int sync){(void)ino;(void)sync;return EFS_OK;}
static void now_ns(uint64_t *sec,uint32_t *ns){*sec=100;*ns=0;}
static uint32_t data_chunk_size(void){return 131072;}
void efs_export_drop_chunks_from(struct efs_export *e,efs_ino_t ino,uint32_t ci){(void)e;(void)ino;(void)ci;}
static void efs_rdcache_invalidate(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}
static void efs_dcache_drop_if_clean(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}
static int efs_client_rpc_setattr(unsigned ex,efs_ino_t ino,uint32_t mask,uint32_t mode,uid_t uid,gid_t gid,uint64_t size,uint64_t mt,uint32_t mn,uint64_t at,uint32_t an,const uint64_t *expect,struct efs_inode *out){(void)expect;(void)ex;(void)ino;(void)mask;(void)mode;(void)uid;(void)gid;(void)size;(void)mt;(void)mn;(void)at;(void)an;mutations++;staged.mode|=in_flight;*out=reply;return EFS_OK;}
static int efs_client_victim_known(efs_ino_t i,int r,struct efs_victim *v){(void)i;(void)r;(void)v;return 0;}
static int efs_client_victim_lookup(efs_ino_t p,const char *n,struct efs_victim *v){(void)p;(void)n;memset(v,0,sizeof(*v));return 0;}
static int efs_client_rpc_unlink(unsigned ex,efs_ino_t p,const char *name,bool directory,const struct efs_victim *vic){(void)vic;(void)ex;(void)p;(void)name;(void)directory;mutations++;return rpc_rc;}
static int efs_client_rpc_past_deadline(void){return 0;}
static uint64_t efs_request_end_ms(void){return 0;}static uint64_t efs_wait_now_ms(void){return 0;}
static int efs_client_retry_pause(unsigned attempt){(void)attempt;return EFS_OK;}
static uint64_t call_deadline;static uint64_t efs_client_rpc_deadline_ms(void){return call_deadline;}static void efs_client_rpc_set_deadline_ms(uint64_t value){call_deadline=value;}
static void efs_client_stage_pin(efs_ino_t ino){(void)ino;}
static void efs_client_stage_unpin(efs_ino_t ino){(void)ino;}
static void efs_client_stage_evict_ino(efs_ino_t ino){(void)ino;}
int efs_export_lookup(struct efs_export *e,efs_ino_t p,const char *name,struct efs_inode *out){(void)e;(void)p;(void)name;*out=staged;return EFS_OK;}
int efs_export_dir_empty(struct efs_export *e,efs_ino_t ino){(void)e;(void)ino;return 1;}
static int first_child_name_cb(struct efs_export *e,uint64_t slot,void *arg){(void)e;(void)slot;(void)arg;return 0;}
int efs_export_foreach_child(struct efs_export *e,efs_ino_t p,efs_child_cb cb,void *arg){(void)e;(void)p;(void)cb;(void)arg;return EFS_OK;}
static int kept_ghost;
int efs_export_unlink_name_ex(struct efs_export *e,efs_ino_t p,const char *name,int keep){(void)e;(void)p;(void)name;kept_ghost=keep;return EFS_OK;}
int efs_export_nlink_dec_ex(struct efs_export *e,efs_ino_t ino,struct efs_inode *out,int keep){(void)e;(void)ino;(void)out;(void)keep;return EFS_OK;}
'''+fn('int efs_client_unlink(')+(fn('static int local_inode(') if 'static int local_inode(' in s else '')+fn('static int setattr_rpc_dual_apply(')+fn('int efs_client_chmod(')+fn('int efs_client_chown(')+fn('static int resize_file(')+fn('int efs_client_truncate(')+fn('static void adopt_rpc_inode(')+(fn('static int inode_mtime_older(') if 'static int inode_mtime_older(' in s else '')+fn('static void overlay_local_size(')+fn('void efs_client_adopt_lookup(')+fn('int efs_client_stat_local(')+fn('int efs_client_stat_open(')+fn('int efs_client_stat_refresh(')+r'''
static void reset(void){
 present=1;dirty=1;pinned=0;rpc_rc=pulls=drops=calls=race_after_miss=0;in_flight=0;
 staged=(struct efs_inode){.ino=42,.parent=1,.mode=S_IFREG|0777,.uid=11,.gid=12,.size=8192,.mtime=10,.nlink=1,.content_epoch=1};strcpy(staged.name,"old");
 reply=staged;reply.parent=2;strcpy(reply.name,"renamed");reply.mode=S_IFREG|0000;reply.uid=21;reply.gid=22;reply.nlink=2;reply.ctime=20;reply.ctime_nsec=8;reply.atime=30;reply.content_epoch=2;reply.size=0;reply.mtime=9;
}
static void authority(const struct efs_inode *out){
 assert(out->mode==reply.mode && out->uid==reply.uid && out->gid==reply.gid);
 assert(out->nlink==reply.nlink && out->parent==reply.parent && !strcmp(out->name,reply.name));
 assert(out->content_epoch==reply.content_epoch && out->ctime==reply.ctime && out->ctime_nsec==reply.ctime_nsec);
 assert(out->atime==reply.atime);
}
/* K220: write() asks no permission question when the held row shows no set-ID bit. A bit any reply shows goes into
 * the held row; no reply takes it out; this mount's own chmod does. */
static void plain(uint32_t held,uint32_t answered){reset();staged.mode=S_IFREG|held;reply=staged;reply.mode=S_IFREG|answered;}
static void setid(void){struct efs_inode out;
 for(int d=0;d<2;d++)for(uint32_t bit=S_ISGID;bit<=S_ISUID;bit<<=1){
  plain(0755,0755|bit);dirty=d;efs_client_adopt_lookup(&reply,&out);assert(staged.mode==(S_IFREG|0755|bit) && out.mode==reply.mode);
  /* an older reply, then one that differs in the link count as well */
  reply.mode=S_IFREG|0755;efs_client_adopt_lookup(&reply,&out);assert((staged.mode&bit) && out.mode==(S_IFREG|0755));
  reply.nlink++;reply.size=0;reply.mtime=11;efs_client_adopt_lookup(&reply,&out);assert(staged.mode&bit);
  /* fstat on the writer: with unpublished data the reply is not adopted, the bit still is */
  plain(0755,0755|bit);dirty=d;assert(!efs_client_stat_open(42,&out));assert((staged.mode&bit) && out.mode==reply.mode);
  reply.mode=S_IFREG|0755;reply.nlink++;assert(!efs_client_stat_open(42,&out));assert(staged.mode&bit);
 }
 plain(0755,04755);rpc_rc=EFS_ERR_NET;assert(!efs_client_stat_open(42,&out));assert(staged.mode==(S_IFREG|0755));
 plain(0755,04755);rpc_rc=EFS_ERR_NOT_FOUND;assert(!efs_client_stat_open(42,&out));assert(staged.mode==(S_IFREG|0755));
 /* utimens and truncate replies older than a held bit */
 plain(04755,0755);assert(!setattr_rpc_dual_apply(42,EFS_SETATTR_MTIME,0,0,0,0,50,0,0,0));assert(staged.mode&S_ISUID);
 plain(04755,0755);assert(!efs_client_truncate(42,0));assert(staged.mode&S_ISUID);
 /* this mount's own chmod removes the bit; one that arrived while it was out stays */
 plain(04755,0755);assert(!efs_client_chmod(42,0755));assert(staged.mode==(S_IFREG|0755));
 plain(0755,0755);in_flight=S_ISUID;assert(!efs_client_chmod(42,0700));assert(staged.mode==(S_IFREG|04700));
 plain(0755,0755);assert(!efs_client_chmod(42,04711));assert(staged.mode==(S_IFREG|04711));
 /* the same inode number answered for another file (new FileID): its bit goes in like any other */
 plain(0755,04755);reply.generation=staged.generation+1;efs_client_adopt_lookup(&reply,&out);assert(staged.mode==(S_IFREG|04755));
 puts("K220 held set-ID bits: taken from any reply, removed only by this mount's chmod PASS");
}
int main(int argc,char **argv){struct efs_inode out;assert(argc==2);
 if(!strcmp(argv[1],"setid") || !strcmp(argv[1],"all"))setid();
 if(!strcmp(argv[1],"setid"))return 0;
 if(!strcmp(argv[1],"unlink") || !strcmp(argv[1],"all")){
  reset();rpc_rc=EFS_ERR_BUSY;mutations=0;assert(efs_client_unlink(1,"replaced",true)==EFS_ERR_BUSY && mutations==1);
  reset();mutations=kept_ghost=0;assert(!efs_client_unlink(1,"replaced",true) && mutations==1 && kept_ghost);
  if(!strcmp(argv[1],"unlink")){puts("cached type never rejects namespace authority; old file ghost retained PASS");return 0;}
 }
 if(strcmp(argv[1],"overlay")){
  reset();mutations=0;assert(!efs_client_chmod(42,staged.mode));assert(mutations==1);
  reset();mutations=0;assert(!efs_client_chown(42,staged.uid,staged.gid));assert(mutations==1);
  reset();mutations=0;assert(!efs_client_truncate(42,staged.size));assert(mutations==1);
  reset();present=0;mutations=0;assert(!efs_client_truncate(42,0) && mutations==1);
  if(!strcmp(argv[1],"mutations")){puts("same cached attributes never suppress authoritative mutations PASS");return 0;}
 }
 reset();efs_client_adopt_lookup(&reply,&out);authority(&out);assert(out.size==8192 && !drops);
 reset();assert(!efs_client_stat_refresh(42,&out));authority(&out);assert(out.size==8192 && calls==1);
 reset();assert(!efs_client_stat_open(42,&out));authority(&out);assert(out.size==8192 && calls==1 && !drops);
 reset();dirty=0;reply.mtime=11;assert(!efs_client_stat_open(42,&out));assert(out.size==0 && staged.size==0 && drops==1);
 asked_n=0;reset();assert(!efs_client_stat_open(42,&out)&&!asked_n);reset();dirty=0;assert(!efs_client_stat_open(42,&out)&&asked_n==1); /* K187: stamped only when adopted */
 /* Open-handle data remains available on an unavailable authority; it is
  * explicitly NOT an authorization row. Fresh refresh must report errors. */
 int errors[]={EFS_ERR_BUSY,EFS_ERR_IO,EFS_ERR_NET,EFS_ERR_ACCES};
 for(unsigned i=0;i<sizeof(errors)/sizeof(errors[0]);i++){
  reset();rpc_rc=errors[i];assert(!efs_client_stat_open(42,&out)&&out.size==8192);
  assert(efs_client_stat_refresh(42,&out)==rpc_rc);
  present=0;assert(efs_client_stat_open(42,&out)==rpc_rc);
 }
 reset();rpc_rc=EFS_ERR_NOT_FOUND;assert(!efs_client_stat_open(42,&out)&&out.nlink==0&&out.size==8192);
 reset();present=dirty=0;assert(!efs_client_stat_refresh(42,&out));authority(&out);assert(out.size==0);
 /* A cache miss does not reserve the slot: another lookup may hydrate it
  * before this RPC returns. That hint must not replace this reply's fields. */
 reset();present=dirty=0;race_after_miss=1;
 assert(!efs_client_stat_open(42,&out));authority(&out);assert(out.size==0);
 /* A late response can represent its earlier capture point. It cannot
  * authorize a later operation through the cache: that operation must fetch
  * its own authority. This runs actual adoption/refresh wrappers, not a model. */
 reset();struct efs_inode latest=reply,late=reply;late.mode=S_IFREG|0777;late.uid=11;late.gid=12;late.parent=1;strcpy(late.name,"old");late.content_epoch=1;
 efs_client_adopt_lookup(&latest,&out);efs_client_adopt_lookup(&late,&out);
 reply=latest;assert(!efs_client_stat_refresh(42,&out));authority(&out);assert(out.size==8192);
 rpc_rc=EFS_ERR_NET;assert(efs_client_stat_refresh(42,&out)==EFS_ERR_NET);
 reset();dirty=0;efs_client_adopt_lookup(&reply,&out);authority(&out);assert(out.size==0 && drops==1);
 /* Once no local data owns EOF, a newer peer shrink is adopted. */
 reset();dirty=0;reply.mtime=11;efs_client_adopt_lookup(&reply,&out);authority(&out);assert(out.size==0&&drops==1);
 puts("client metadata authority: dirty EOF isolated from fresh DAC/names/epoch; open-ghost and strict RPC failures PASS");
}
'''
d=Path(tempfile.mkdtemp(prefix='efs-bb-authority-'))
def build(text,name):
    c=d/(name+'.c');c.write_text(text)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(c),'-pthread','-o',str(d/name)],check=True)
    return str(d/name)
try:
    subprocess.run([build(code,'test'),args.case],check=True,timeout=10)
    if args.case in ('setid','all'):
        mutants=[('adopt drops the bit','local.mode |= setid;\n        int newer_rev','(void)0;\n        int newer_rev'),
            ('adopt skips the write-back','newer_rev || setid)','newer_rev)'),
            ('fstat drops the bit','cur.mode |= setid;','(void)0;'),
            ('fstat skips the write-back','rpc.nlink != local.nlink || setid','rpc.nlink != local.nlink'),
            ('setattr reply removes','out.mode |= cur.mode & (S_ISUID | S_ISGID);','(void)0;'),
            ('truncate reply removes','out.mode |= held.mode & (S_ISUID | S_ISGID);','(void)0;'),
            ('chmod removes an arrival','mode | arrived','((void)arrived, mode)'),
            ('chmod never removes','mode | arrived','((void)arrived, mode | cur.mode)')]
        for name,a,b in mutants:
            assert code.count(a)==1,name+' did not apply'
            p=subprocess.run([build(code.replace(a,b),'mutant'),'setid'],capture_output=True,timeout=10)
            assert p.returncode!=0,name+' mutant survived'
        print('K220 held set-ID bits:',len(mutants),'mutants killed')
except BaseException:
    print('kept BB authority failure',d)
    raise
else:
    import shutil
    shutil.rmtree(d)

# A collision can only discard a hint. Check real production slots and
# invalidation epochs independently of the namespace adapters above.
if args.case in ('all','unlink'):
    rpc=(root/'src/client/inode_rpc.c').read_text()
    hints=rpc[rpc.index('#define VIC_BITS'):rpc.index('/* The victim of `name`')]
    fixture=r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <sys/stat.h>
static void efs_client_published_note(efs_ino_t i,uint64_t e,uint64_t s){(void)i;(void)e;(void)s;}
''' + hints + r'''
int main(void) {
    struct efs_inode r={.ino=1,.generation=3,.revision=4,.mode=S_IFREG,.size=8,.nlink=1};
    struct efs_victim v;
    const efs_ino_t first=r.ino;
    vic_note(&r);
    assert(efs_client_victim_known(first,1,&v) && v.ino==first && v.generation==3 &&
           v.revision==4 && v.size==8 && v.nlink==1);
    for (r.ino=2;r.ino < VIC_SLOTS*8u;r.ino++)
        if (vic_slot(r.ino)==vic_slot(first)) break;
    assert(r.ino<VIC_SLOTS*8u);
    vic_note(&r);
    assert(!efs_client_victim_known(first,1,&v));
    assert(efs_client_victim_known(r.ino,1,&v) && v.ino==r.ino);
    vic_mut(first);
    assert(!efs_client_victim_known(r.ino,1,&v));
    r.revision=0;
    vic_note(&r);
    assert(!efs_client_victim_known(r.ino,1,&v));
    r.revision=3;
    for(unsigned i=1;i<=2048;i++){
        r.ino=((uint64_t)i<<12)|7;
        vic_note(&r);
    }
    unsigned kept=0;
    for(unsigned i=1;i<=2048;i++){
        r.ino=((uint64_t)i<<12)|7;
        if(efs_client_victim_known(r.ino,1,&v)){
            assert(v.ino==r.ino && v.revision==3);
            kept++;
        }
        vic_mut(r.ino);
        assert(!efs_client_victim_known(r.ino,1,&v));
    }
    assert(kept>=1800);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='efs-victim-') as folder:
        source=Path(folder)/'hints.c'
        source.write_text(fixture)
        exe=source.with_suffix('')
        subprocess.run(shlex.split(os.environ.get('CC','cc')) +
            ['-std=gnu11','-Werror','-Wall','-Wextra','-pthread','-I'+str(root/'include'),
             str(source),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True,timeout=10)
    print('Unlink victim hints: burst, collision, invalidation, revision PASS')
