"""Direct-I/O set-ID clearing precedes bytes on both real low-level callbacks."""
import os,pathlib,re,subprocess,tempfile
import csrc
from sanitize_env import cflags,wrap
s=csrc.module('efs_fuse');root=pathlib.Path(__file__).resolve().parents[1]
def fn(name):
    m=re.search(r'^(?:static )?(?:int|void) '+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,'missing '+name
    return s[m.start():s.index('\n}',m.end())+2]
pre=r'''
#include "efs_fuse/delegation.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
typedef uint64_t fuse_ino_t;
#define fills_chunk(n) ((void)(n),0)
#define efs_delegation_more_coming(fi) ((void)(fi))
typedef void *fuse_req_t;
struct fuse_ctx{uid_t uid;gid_t gid;};
struct fuse_file_info{uint64_t fh;int flags;};
struct fuse_bufvec{size_t size;};

/* The existing workload has one writer. Exercise the entry and leave
 * around its original write, including failures before any bytes move. */
static int active_delegation;
int efs_delegation_enter(struct fuse_file_info *fi, struct efs_delegation_use *use)
{
    (void)fi;
    assert(!use->shared && !active_delegation);
    active_delegation = 1;
    use->file = (void *)&active_delegation; /* fi may be NULL here */
    return EFS_OK;
}
void efs_delegation_leave(struct efs_delegation_use *use)
{
    if (!use->file)
        return;
    assert(!use->shared && active_delegation);
    active_delegation = 0;
}
void efs_delegation_flush_unknown(struct fuse_file_info *fi,uint64_t cookie)
{
    (void)fi; (void)cookie; assert(0 && "sole writer captured a shared error");
}
static int shared_write_finish(efs_ino_t ino,struct fuse_file_info *fi,off_t off,size_t size,int rc,uint64_t cookie,int *unknown)
{
    (void)ino; (void)fi; (void)off; (void)size; (void)rc; (void)cookie; (void)unknown;
    assert(0 && "sole writer finished a shared write"); return EFS_ERR_IO;
}
int efs_dcache_shared_write_begin(efs_ino_t ino) { (void)ino; assert(0 && "sole writer listed a shared write"); return -1; }
void append_shared_begin(void) { assert(0 && "sole writer kept a shared append"); }
int efs_delegation_write_begin(struct efs_delegation_use *use) { (void)use; return 0; }
void efs_delegation_write_end(struct efs_delegation_use *use) { (void)use; }
void efs_dcache_shared_write_end(int cell) { assert(cell < 0); }
static int shared_write_refresh(efs_ino_t ino, struct fuse_file_info *fi, off_t off, size_t size, uint64_t *cookie)
{
    (void)ino; (void)fi; (void)off; (void)size; (void)cookie;
    assert(0 && "sole writer entered shared refresh");
    return EFS_ERR_IO;
}
/* tests/test_write_taken_back_exclusive.py runs the real one. */
static int write_taken_back(efs_ino_t i,const struct fuse_file_info *f,off_t o,size_t n){(void)i;(void)f;(void)o;(void)n;return 0;}
static uint64_t efs_client_metadata_seq;
int efs_metadata_begin(struct efs_metadata_barrier *b, const struct efs_inode *row, int reading)
{
    /* K392: a barrier waits for the write()s that hold the file, so it must not be begun by one of them. */
    assert(!active_delegation && !efs_client_metadata_seq && row->ino == 42 && !reading);
    b->id.seq = 1;
    return EFS_OK;
}
int efs_metadata_local(struct efs_metadata_barrier *b,const struct efs_inode *row){(void)b;(void)row;return EFS_OK;}
int efs_client_stat_open(efs_ino_t i,struct efs_inode *r){(void)i;(void)r;return EFS_ERR_IO;}
int efs_metadata_end(struct efs_metadata_barrier *b)
{
    (void)b;
    assert(!efs_client_metadata_seq);
    return EFS_OK;
}
static struct fuse_ctx ctx={100,100};
static fuse_req_t t_req;static uint64_t ll_t0;
static const struct fuse_ctx *ll_ctx(void){assert(t_req);return &ctx;}
#define CAP_CHOWN 0
#define CAP_DAC_OVERRIDE 1
#define CAP_DAC_READ_SEARCH 2
#define CAP_FOWNER 3
#define CAP_FSETID 4
/* K450: stands for /proc; here uid 0 has every capability (tests/test_k450_capable.py runs the real one). */
static int capable; /* a non-root caller holding the capability */
static int __attribute__((unused)) caller_capable(int c,long long u,long long g){(void)c;(void)u;(void)g;return ctx.uid==0||capable;}
static struct efs_inode row;
static fuse_ino_t requested_ino=42;
static int __attribute__((unused)) virt_kind(fuse_ino_t i){return i==99;}
static int refresh_rc,chmod_rc,chmods,writes,reply;
static int flushes,truncates,flush_rc,truncate_rc,permission_error,truncating;
static uint64_t truncate_deadline_seen;
static uint64_t now_ms=1000,deadline,ceiling=31000;
static uint64_t stats_now_ms(void){return now_ms;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
#define EFS_WAIT_B_MS 30000u /* progress.h */
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_rpc_past_deadline(void){return deadline && now_ms>=deadline;}
/* K171: a write() takes one wait scope, which ends only where a caller's deadline does. */
struct efs_wait_scope{int unused;};
static int scoped;
static void efs_wait_scope_enter(struct efs_wait_scope*s,uint64_t end){(void)s;assert(end==deadline&&!scoped);scoped++;}
static void efs_wait_scope_leave(struct efs_wait_scope*s){(void)s;assert(scoped==1);scoped--;}

static struct {uint64_t export_id;} g_client __attribute__((unused));
/* K220: the row the mount holds, apart from the authority's `row`. Default: none held. */
static int held_rows;static mode_t held_mode;static unsigned asks;
static int __attribute__((unused)) efs_client_stat_local(fuse_ino_t i,struct efs_inode*r){assert(i==42||i==99);if(!held_rows)return EFS_ERR_NOT_FOUND;*r=row;r->mode=held_mode;return 0;}
static int watched;
static int __attribute__((unused)) efs_client_rpc_getattr_permissions(uint64_t e,fuse_ino_t i,struct efs_inode*r){(void)e;asks++;assert(i==42);assert(truncating?(!deadline || deadline<=ceiling):scoped&&watched);if(truncating){assert(!flushes);truncate_deadline_seen=deadline;}*r=row;return refresh_rc;}
static int __attribute__((unused)) efs_client_stat_refresh(fuse_ino_t i,struct efs_inode*r){(void)i;assert(truncating && !flushes);*r=row;return refresh_rc;}
static int efs_client_chmod(fuse_ino_t i,mode_t m){assert(i==42&&(truncating||watched)&&efs_client_metadata_seq);chmods++;if(!chmod_rc)row.mode=m;return chmod_rc;}
static int fuse_stat_errno(int r){return r==EFS_ERR_NOT_FOUND?-ENOENT:r==EFS_ERR_BUSY?-EBUSY:-EIO;}
static int efs_rc_to_errno(int r){return r==EFS_ERR_NOT_FOUND?-ENOENT:r==EFS_ERR_BUSY?-EBUSY:r==EFS_ERR_AGAIN?-EAGAIN:r?-EIO:0;}
static void fuse_reply_err(fuse_req_t r,int e){(void)r;reply=-e;}
static void fuse_reply_write(fuse_req_t r,size_t n){(void)r;reply=(int)n;}
static size_t __attribute__((unused)) fuse_buf_size(struct fuse_bufvec*v){return v->size;}
/* The entries' other parts: the interrupt watch is held from before the removal to the reply. */
static void fuse_interrupt_watch(void){assert(scoped&&!watched);watched=1;}
static int fuse_interrupt_end(int r){assert(scoped&&watched);watched=0;return r;}
static int efs_fuse_sync_write_result(int r,struct fuse_file_info*f){(void)f;return r;}
static int fuse_write_admission_error(const char*e,const char*s,int r,size_t n,off_t o,const struct fuse_file_info*f){(void)e;(void)s;(void)n;(void)o;(void)f;return r;}
static int efs_fuse_write_run(const char*p,const char*b,size_t n,off_t o,struct fuse_file_info*f){
 (void)p;(void)b;assert(scoped);writes++;
 if(!f || !f->fh || (f->flags&O_ACCMODE)==O_RDONLY)return -EBADF;
 if(o<0)return -EINVAL;
 if(n && ctx.uid && !capable && requested_ino==42){assert(!(row.mode&S_ISUID));if(row.mode&S_IXGRP)assert(!(row.mode&S_ISGID));}
 return (int)n;
}
static int efs_fuse_write_buf_run(const char*p,struct fuse_bufvec*v,off_t o,struct fuse_file_info*f){return efs_fuse_write_run(p,"x",v->size,o,f);}
static int check_access(const struct efs_inode*r,uid_t u,gid_t g,int mask){(void)r;(void)u;(void)g;assert(mask==W_OK);return permission_error;}
static int efs_append_flush_report(const char*c,efs_ino_t i){(void)c;assert(i==42);flushes++;return flush_rc;}
static int efs_client_truncate(efs_ino_t i,uint64_t n){assert(i==42 && n==0);truncates++;if(ctx.uid){assert(!(row.mode&S_ISUID));if(row.mode&S_IXGRP)assert(!(row.mode&S_ISGID));}return truncate_rc;}
'''
main=r'''
static void reset(mode_t mode){held_rows=0;held_mode=0;asks=0;now_ms=1000;efs_client_rpc_set_deadline_ms(0);ceiling=31000;requested_ino=42;row.ino=42;row.mode=S_IFREG|mode;ctx.uid=100;refresh_rc=chmod_rc=chmods=writes=reply=0;flushes=truncates=flush_rc=truncate_rc=permission_error=truncating=0;truncate_deadline_seen=0;}
static void go(int vector,size_t n,off_t off,struct fuse_file_info *f){
 struct fuse_bufvec v={n};uint64_t saved=deadline;
 if(vector)ll_write_buf_run((void*)1,requested_ino,&v,off,f);else ll_write_run((void*)1,requested_ino,"abc",n,off,f);
 assert(!t_req && !scoped && !watched && deadline==saved);
}
static void hold(mode_t mode){held_rows=1;held_mode=mode;}
static int cut(struct fuse_file_info*f){
 uint64_t saved=deadline;t_req=(void*)1;truncating=1;
 int r=efs_fuse_truncate_ino(42,0,f);
 truncating=0;t_req=0;assert(deadline==saved);return r;
}
int main(void){
 struct fuse_file_info f={42,O_WRONLY};
 for(int vector=0;vector<2;vector++){
  reset(06777);go(vector,3,0,&f);assert(reply==3 && chmods==1 && writes==1 && (row.mode&07777)==0777);
  reset(02644);go(vector,3,0,&f);assert(reply==3 && chmods==0 && (row.mode&07777)==02644);
  reset(06755);go(vector,0,0,&f);assert(reply==0 && !chmods && (row.mode&07777)==06755);
  reset(06755);ctx.uid=0;go(vector,3,0,&f);assert(reply==3 && !chmods && (row.mode&07777)==06755);
  reset(06755);go(vector,3,-1,&f);assert(reply==-EINVAL && !chmods);
  reset(06755);f.flags=O_RDONLY;go(vector,3,0,&f);assert(reply==-EBADF && !chmods);f.flags=O_WRONLY;
  reset(06755);f.fh=0;go(vector,3,0,&f);assert(reply==-EBADF && !chmods);f.fh=42;
  reset(06755);requested_ino=99;go(vector,3,0,&f);assert(reply==3 && !chmods);
  /* A blocking write() is never answered EAGAIN or EBUSY; with O_NONBLOCK it is EAGAIN. */
  reset(06755);deadline=1000;go(vector,3,0,&f);assert(reply==-EIO && !chmods && !writes);
  for(int nb=0;nb<2;nb++){
   f.flags=O_WRONLY|(nb?O_NONBLOCK:0);int want=nb?-EAGAIN:-EIO;
   reset(06755);deadline=1000;go(vector,3,0,&f);assert(reply==want && !chmods && !writes);
   reset(06755);refresh_rc=EFS_ERR_BUSY;go(vector,3,0,&f);assert(reply==want && !chmods && !writes);
   reset(06755);chmod_rc=EFS_ERR_BUSY;go(vector,3,0,&f);assert(reply==want && chmods==1 && !writes);
   reset(06755);chmod_rc=EFS_ERR_AGAIN;go(vector,3,0,&f);assert(reply==want && chmods==1 && !writes);
  }
  f.flags=O_WRONLY;
  reset(06755);deadline=2000;ceiling=2000;go(vector,3,0,&f);assert(reply==3);
  reset(06755);refresh_rc=EFS_ERR_NET;go(vector,3,0,&f);assert(reply==-EIO && !chmods && !writes);
  reset(06755);chmod_rc=EFS_ERR_NET;go(vector,3,0,&f);assert(reply==-EIO && chmods==1 && !writes);
  /* K220: no set-ID bit held: no attribute read, whether or not the metadata member answers. */
  reset(0644);hold(S_IFREG|0644);go(vector,3,0,&f);assert(reply==3 && writes==1 && !asks && !chmods);
  reset(0755);hold(S_IFREG|0755);refresh_rc=EFS_ERR_NET;go(vector,3,0,&f);assert(reply==3 && !asks);
  /* A bit held: asked (again under the barrier) and cleared before the bytes are taken (efs_fuse_write asserts it). */
  reset(04755);hold(S_IFREG|04755);go(vector,3,0,&f);assert(reply==3 && asks==2 && chmods==1 && (row.mode&07777)==0755);
  reset(02755);hold(S_IFREG|02755);go(vector,3,0,&f);assert(reply==3 && asks==2 && chmods==1 && (row.mode&07777)==0755);
  reset(06755);hold(S_IFREG|06755);refresh_rc=EFS_ERR_NET;go(vector,3,0,&f);assert(reply==-EIO && asks==1 && !writes);
  /* set-group-ID without group execute is held as a bit: asked, kept. */
  reset(02644);hold(S_IFREG|02644);go(vector,3,0,&f);assert(reply==3 && asks==1 && !chmods && (row.mode&07777)==02644);
  /* A stale held bit (the member's row has none): every write() asks, nothing is written back. */
  reset(0755);hold(S_IFREG|04755);go(vector,3,0,&f);go(vector,3,0,&f);assert(reply==3 && asks==2 && !chmods && writes==2);
  /* After the clear the held row has no bit (that half: test_client_metadata_authority): the next write() skips. */
  reset(06755);hold(S_IFREG|06755);go(vector,3,0,&f);assert(asks==2 && chmods==1);
  hold(row.mode);go(vector,3,0,&f);assert(reply==3 && asks==2 && chmods==1 && writes==2);
  /* CAP_FSETID with a held bit: uid 0 asks no request, another uid one attribute read; the bit stays (K450). */
  reset(06755);hold(S_IFREG|06755);ctx.uid=0;go(vector,3,0,&f);assert(reply==3 && writes==1 && asks==0 && !chmods && (row.mode&07777)==06755);
  reset(06755);hold(S_IFREG|06755);capable=1;go(vector,3,0,&f);assert(reply==3 && asks==1 && !chmods && (row.mode&07777)==06755);capable=0;
  /* Unknown: no row, or a row without a mode. */
  reset(06755);go(vector,3,0,&f);assert(reply==3 && asks==2 && chmods==1);
  reset(06755);hold(0);go(vector,3,0,&f);assert(reply==3 && asks==2 && chmods==1);
 }
 /* Truncate asks whatever is held. */
 reset(0644);hold(S_IFREG|0644);assert(!cut(&f));assert(asks==1 && truncates==1);
 reset(06777);f.flags=0;assert(!cut(&f));assert(chmods==1 && truncates==1 && flushes==1 && truncate_deadline_seen==0); /* K510: a truncate sets no bound of its own */
 reset(06777);ctx.uid=200;assert(!cut(0));assert(chmods==1 && truncates==1);
 reset(06755);permission_error=-EACCES;assert(cut(0)==-EACCES && !chmods && !flushes && !truncates);
 reset(06755);flush_rc=EFS_ERR_IO;assert(cut(&f)==-EIO && chmods==1 && !truncates);
 reset(06755);refresh_rc=EFS_ERR_NET;assert(cut(&f)==-EIO && !chmods && !truncates && !flushes);
 reset(06755);chmod_rc=EFS_ERR_NET;assert(cut(&f)==-EIO && chmods==1 && !truncates);
 reset(02644);assert(!cut(&f));assert(!chmods && (row.mode&07777)==02644);
 reset(06755);ctx.uid=0;assert(!cut(&f));assert(!chmods && (row.mode&07777)==06755);
 reset(06755);deadline=1000;assert(cut(&f)==-EAGAIN && !chmods && !flushes && !truncates);
 reset(06755);deadline=2000;ceiling=2000;assert(!cut(&f));assert(truncate_deadline_seen==2000);
 return 0;
}
'''
body='static void efs_dcache_truncate_scope(int on) { (void)on; }\nstatic void efs_dcache_truncate_unread(efs_ino_t i, uint64_t n) { (void)i; (void)n; }\n'+'\n'.join(fn(n) for n in ['fuse_kill_privileges','fuse_kill_write_privileges','fuse_write_errno','fuse_write_remove_privileges','efs_fuse_write','efs_fuse_write_buf','ll_write_run','ll_write_buf_run','efs_fuse_truncate_run','truncate_same_size_own','efs_fuse_truncate_ino'])
def run(body):
    with tempfile.TemporaryDirectory(prefix='efs-write-privileges-') as d:
        c=pathlib.Path(d)/'a.c';c.write_text(pre+body+main)
        p=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-g','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(c),'-o',d+'/a'],capture_output=True,text=True)
        assert p.returncode==0,p.stderr
        return subprocess.run(wrap()+[d+'/a'],stderr=subprocess.DEVNULL,timeout=10).returncode
assert run(body)==0,'production write privilege clearing failed'
mutants=[('dirty EOF adoption',body.replace('efs_client_rpc_getattr_permissions(g_client.export_id, (efs_ino_t)ino, &row)','efs_client_stat_refresh((efs_ino_t)ino, &row)')),
 ('SUID retained',body.replace('row.mode & ~S_ISUID','row.mode')),
 ('SGID retained',body.replace('mode &= ~S_ISGID;','mode &= ~0;')),
 ('clearing without a barrier',body.replace('if (efs_client_metadata_seq) /* truncate','if (1) /* truncate')),
 ('clearing under the write\'s own hold',body.replace('int rc = efs_client_rpc_past_deadline() ? 0 :','(void)efs_delegation_enter(fi, &use);\n    int rc = efs_client_rpc_past_deadline() ? 0 :')),
 ('WRITE bypass',body.replace('fuse_write_remove_privileges(ino, fi, size, offset);','0;')),
 ('WRITE_BUF bypass',body.replace('fuse_write_remove_privileges(ino, fi, buf ? fuse_buf_size(buf) : 0, offset);','0;')),
 ('caller deadline dropped',body.replace('efs_wait_scope_enter(&scope, previous);','efs_wait_scope_enter(&scope, 0);')),
 ('removal before the interrupt watch',body.replace('    fuse_interrupt_watch();\n','    (void)fuse_write_remove_privileges(ino, fi, 3, offset);\n    fuse_interrupt_watch();\n')),
 ('refused removal accepts bytes',body.replace('    if (rc == 0)\n        rc = efs_fuse_write_run(','    rc = efs_fuse_write_run(')),
 ('EBUSY reaches the caller',body.replace('return rc == -EBUSY ? -EAGAIN : rc;','return rc;').replace('    if (rc == -EBUSY) /* write() has no EBUSY: the refusal of a wait is "not now" */\n        rc = -EAGAIN;\n','')),
 ('virtual metadata mutation',body.replace('virt_kind(ino) || ', '')),
 ('truncate bypass',body.replace('int prc = fuse_kill_privileges(ino);','int prc = 0;')),
 ('truncate premature publication',body.replace('int prc = fuse_kill_privileges(ino);','int prc = (efs_append_flush_report("truncate", (efs_ino_t)ino), fuse_kill_privileges(ino));')),
 ('truncate sets its own 8 s bound',body.replace('int prc = fuse_kill_privileges(ino);','deadline = now_ms + 8000; int prc = fuse_kill_privileges(ino);')),
 ('CAP_FSETID ignored',body.replace(' || (ctx->uid && caller_capable(CAP_FSETID, -1, -1))','')),
 ('uid 0 asks the row first',body.replace('!ctx->uid && caller_capable','0 && caller_capable')),
 ('zero stripped',body.replace('if (!size || off < 0', '(void)size; if (off < 0')),
 ('held row ignored',body.replace('!(held.mode & (S_ISUID | S_ISGID)))','0)')),
 ('held SUID skipped',body.replace('!(held.mode & (S_ISUID | S_ISGID)))','!(held.mode & S_ISGID))')),
 ('held SGID skipped',body.replace('!(held.mode & (S_ISUID | S_ISGID)))','!(held.mode & S_ISUID))')),
 ('row without mode skips',body.replace('S_ISREG(held.mode) &&','')),
 ('no row skips',body.replace('efs_client_stat_local((efs_ino_t)ino, &held) == EFS_OK &&','(held.mode = 0, efs_client_stat_local((efs_ino_t)ino, &held) != -12345) &&').replace('S_ISREG(held.mode) &&',''))]
# The zero mutant still reads size so -Werror does not substitute for the oracle.
# size remains explicitly consumed in the zero-write mutant.
for name,m in mutants:
    assert m!=body,name+' did not apply'
    m=m.replace('    int n;', '    int n; (void)ino;').replace('    uint64_t previous = efs_client_rpc_deadline_ms();\n', '    uint64_t previous = efs_client_rpc_deadline_ms(); (void)previous; (void)ino;\n')
    assert run(m)!=0,name+' mutant survived'
print('PASS direct-I/O privilege removal: both write callbacks and authorized truncate, one wait scope and no total for a write(), truncate with no bound of its own (K510), pre-mutation failure and preservation;',len(mutants),'mutants killed')
