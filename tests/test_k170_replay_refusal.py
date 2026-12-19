#!/usr/bin/env python3
"""K170: a buffer the budget refuses to the pressure REPORT's STALE replay is a budget cut, not ENOMEM.

Real bufpool, real efs_client_report_pressure_ino, replay_fan_run, dcache_replay_stale_ex and
both replay bodies (src/client/write.c), real pressure_flush_locked (efs_fuse/append.c). The
other adapters are test_k38_stale_span_replay.py's; report_dirty_ino_complete is a model that
only runs the replay fan.
Modes: (refused) the copy, the merge base and the no-body image each report DRAIN_BUDGET inside
the pressure REPORT and NOMEM outside it; (malloc) a real malloc failure stays NOMEM; (own) what a
replay thread frees is not another thread's event; (keep) a REPORT cut does not replace the
flush's real NOMEM.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]
k38 = {'__file__': str(root / 'tests/test_k38_stale_span_replay.py')}
exec((root / 'tests/test_k38_stale_span_replay.py').read_text().split('with tempfile.TemporaryDirectory')[0], k38)
fn, block = k38['fn'], k38['block']
src, append = k38['src'], csrc.module('efs_fuse')


def cfn(text, signature):
    a = text.index(signature)
    return text[a:text.index('\n}', a) + 2] + '\n'


def swap(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


code = k38['code'].split('static void reset(void)')[0]
code = swap(code, 'static void wb_error_record_resolve(efs_ino_t ino){(void)ino;}\n', '') # K403: the real resolve, sliced below
code = swap(code, 'void *efs_buf_alloc(uint32_t len){return malloc(len);}\nvoid efs_buf_free(void *p,uint32_t len){(void)len;free(p);}\n'
            'void *efs_buf_alloc_result(uint32_t len,int *rc){void *p=malloc(len);*rc=p?EFS_OK:EFS_ERR_NOMEM;return p;}\n', r'''
static int fail_malloc;
static void *test_malloc(size_t n){return fail_malloc?NULL:malloc(n);}
#define malloc test_malloc
#include "src/client/progress.c"
#include "src/client/bufpool.c"
#define BASE_STEP(rc, call) ((rc) = (call)) /* K171: its deadline is not looked at here */
#undef malloc
void efs_setting_u64(const char *n,unsigned long long v){(void)n;(void)v;}
int efs_rdma_zc_region_add(void *p,size_t n){(void)p;(void)n;return 0;}
int efs_client_session_fenced(void){return 0;}
uint64_t efs_client_rpc_deadline_ms(void){return 0;}
void efs_client_rpc_last_answer(uint32_t *n, uint32_t *s) { *n = 0; *s = 0; } /* K237 */
uint64_t efs_net_deadline_ms(void){return 0;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
int efs_client_rpc_past_deadline(void){return 0;}
#define REPLAY_THREADS 16
''')
code = swap(code, 'static void dcache_ensure(void){}\n', r'''/* With `meet` set, two replay threads each take one record. */
static int meet,arrived;static pthread_mutex_t meet_mu=PTHREAD_MUTEX_INITIALIZER;static pthread_cond_t meet_cv=PTHREAD_COND_INITIALIZER;
static void dcache_ensure(void){
 if(!meet)return;
 pthread_mutex_lock(&meet_mu);arrived++;pthread_cond_broadcast(&meet_cv);while(arrived<2)pthread_cond_wait(&meet_cv,&meet_mu);pthread_mutex_unlock(&meet_mu);
}
''')
a = code.index('static int replay_fan_run(struct stale_pair *rp,uint64_t n)\n{int error')
b = code.index('static uint64_t report_mono_ms', a)
stub = code[a:b]
code = (code[:a] + 'static int dcache_replay_stale_ex(efs_ino_t ino,uint32_t ci,int absent);\n' +
        '#define WB_ERROR_BUCKETS 256\n' + block('struct wb_inode_error {', '\n};') + '\n' +
        'static pthread_mutex_t g_wb_error_mu = PTHREAD_MUTEX_INITIALIZER;\nstatic struct wb_inode_error *g_wb_errors[WB_ERROR_BUCKETS];\n' +
        fn('wb_error_get') + fn('wb_error_retire') + fn('wb_error_record_lost') + fn('wb_error_record_resolve') + fn('dcache_newer_dirt') + fn('dcache_owed_clear_locked') +  # K403: real slices, before first use
        'static __thread struct efs_progress *t_bg_report;\n' +
        fn('own_wait_expired') + '\n' +
        block('struct replay_fan {', '\n};') + '\n' + fn('replay_fan_thread') + '\n' + fn('replay_fan_run') + '\n' + code[b:])
# the wrapper's definition, not the forward declaration the source has first
wrapper = src.index('static int dcache_replay_stale_ex(efs_ino_t ino, uint32_t ci, int absent)\n{')
code += src[wrapper:src.index('\n}', wrapper) + 2] + '\n' + r'''
static struct stale_pair pairs[2];static uint64_t npairs=1;
static int report_dirty_ino_complete(efs_ino_t ino,int sync,int wait_held){(void)ino;assert(sync&&!wait_held);return replay_fan_run(pairs,npairs);}
''' + cfn(src, 'int efs_client_report_pressure_ino(efs_ino_t only_ino)') + r'''
static int flush_rc,report_rc;
static int flush_model(efs_ino_t i){(void)i;return flush_rc;}
static int report_model(efs_ino_t i){(void)i;return report_rc;}
#define efs_dcache_flush_pressure_ino flush_model
#define efs_client_report_pressure_ino report_model
''' + cfn(append, 'static int pressure_flush_locked(efs_ino_t ino)') + r'''
#undef efs_client_report_pressure_ino
static uint8_t body_bytes[LEN];
static void *held[1<<15];static int nheld;
/* Every byte a drain may take, then `spare` buffers given back. */
static void fill(int spare){
 efs_buf_drain_enter();
 while((held[nheld]=efs_buf_alloc(EFS_CHUNK_SIZE)))assert(++nheld<(1<<15));
 while((held[nheld]=efs_buf_alloc(1)))assert(++nheld<(1<<15));
 efs_buf_drain_leave();
 while(spare--)efs_buf_free(held[--nheld],EFS_CHUNK_SIZE);
}
static void with_body(void){
 memset(&slot,0,sizeof(slot));slot.ino=INO;slot.ci=CI;slot.data=body_bytes;slot.len=LEN;
}
static void without_body(void){
 memset(&slot,0,sizeof(slot));
 struct efs_put_ticket t={.object=SPAN_A,.id={.seq=105},.inode_gen=1,.fragment_len=LEN/2,.member_mask=7};
 putid_note(INO,CI,SPAN_A,5,nodes,cks,SPAN_OFF,SPAN_LEN,0,0,NULL,OLD_BASE,&t);
}
static void expect(const char *what){
 int in=efs_client_report_pressure_ino(INO),out=replay_fan_run(pairs,npairs);
 printf("refused %s: pressure REPORT rc=%d, foreground rc=%d\n",what,in,out);fflush(stdout);
 assert(in==EFS_ERR_DRAIN_BUDGET);
 assert(out==EFS_ERR_NOMEM);
 assert(!efs_buf_pressure_alloc_active());
}
int main(int argc,char **argv){
 assert(argc==2);
 pairs[0]=pairs[1]=(struct stale_pair){.ino=INO,.ci=CI};
 if(!strcmp(argv[1],"refused")){
  fill(0);with_body();expect("copy");
  efs_buf_free(held[--nheld],EFS_CHUNK_SIZE);with_body();expect("merge base");
  fill(0);without_body();expect("no-body image");
 }else if(!strcmp(argv[1],"malloc")){
  with_body();fail_malloc=1;
  int rc=efs_client_report_pressure_ino(INO);printf("malloc rc=%d\n",rc);
  assert(rc==EFS_ERR_NOMEM);
 }else if(!strcmp(argv[1],"own")){
  /* One buffer free: each of two replay threads takes it as its copy, is refused the base and frees it. */
  fill(1);with_body();
  struct efs_buf_pressure_waiter w;efs_buf_pressure_begin(&w);efs_buf_pressure_reset();
  meet=1;npairs=2;
  int rc=efs_client_report_pressure_ino(INO);
  printf("own rc=%d arrived=%d foreign=%d\n",rc,arrived,w.foreign);fflush(stdout);
  assert(rc==EFS_ERR_DRAIN_BUDGET&&arrived==2);
  assert(!w.foreign);
  efs_buf_pressure_end(&w);
 }else if(!strcmp(argv[1],"keep")){
  flush_rc=EFS_ERR_NOMEM;report_rc=EFS_ERR_DRAIN_BUDGET;assert(pressure_flush_locked(INO)==EFS_ERR_NOMEM);
  flush_rc=EFS_OK;assert(pressure_flush_locked(INO)==EFS_ERR_DRAIN_BUDGET);
  flush_rc=EFS_ERR_DRAIN_BUDGET;report_rc=EFS_ERR_IO;assert(pressure_flush_locked(INO)==EFS_ERR_IO);
 }else assert(!"mode");
 return 0;
}
'''
modes = os.environ.get('K170_MODES', 'refused malloc own keep').split()
with tempfile.TemporaryDirectory(prefix='efs-k170-replay-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
                   '-Wno-unused-function', '-Wno-unused-variable',
                   '-Wno-misleading-indentation', '-pthread'] +
                   # gcc 11 at -O1: pthread_cleanup_push in efs_buf_pressure_wait is a setjmp, and `rc` trips -Wclobbered;
                   # gcc 12 and later under TSan: __atomic_thread_fence is not modelled (-Wtsan, the fences are K153's)
                   ([] if 'clang' in subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['--version'],
                                                    capture_output=True, text=True).stdout else ['-Wno-clobbered', '-Wno-tsan']) +
                   cflags() +
                   ['-I' + str(root), '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), '-o', str(p.with_suffix(''))], check=True)
    for mode in modes:
        subprocess.run(wrap() + [str(p.with_suffix('')), mode], check=True, timeout=timeout(30))
print('K170 replay PASS: a refused replay buffer is a budget cut inside the pressure REPORT only')
