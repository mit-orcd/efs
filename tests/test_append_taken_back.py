#!/usr/bin/env python3
"""An O_APPEND write() staged into a chunk that a failed shared write() had taken back was discarded with it.

The failed write()'s upload is still out, so shared_take_back_chunk() marks the entry and keeps it. The append joins that
entry, and the discard at the upload's end (dcache_snapshot_done) drops the entry whole, the appended bytes too: the
write() returns its count and nothing is left to publish. Sliced: the production efs_client_append_stage_enter() and
_commit(), shared_take_back_chunk() and dcache_snapshot_done(), with the K491 unit's drop functions. Not sliced: the
REPORT (a chunk without an entry has nothing to publish) and the "reserve" flush, which here is the upload's end."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
k491 = (root / 'tests/test_k491_discard_gap.py').read_text()
ns = {'__file__': str(root / 'tests/test_k491_discard_gap.py')}
exec(k491.split('\nwith tempfile.TemporaryDirectory')[0], ns)
source, w, fn = ns['source'], ns['w'], ns['fn']


def struct(name):
    start = w.index('\nstruct %s {' % name) + 1
    return w[start:w.index('\n};', start) + 3] + '\n'


def sub(old, new):
    global source
    assert old in source, old  # the fixture is another test's: a stub that moved must fail here
    source = source.replace(old, new)


sub('static struct { struct dcache_ent e[4]; } g_dcache;',
    'static struct { struct dcache_ent e[4]; pthread_mutex_t shard[1]; uint64_t pressure_slots[1][1], chain_slots[1]; } '
    'g_dcache={.shard={PTHREAD_MUTEX_INITIALIZER},.pressure_slots={{0xf}}};')
sub('int main(void) {\n    int lost=0;', 'int k491_main(void) {\n    int lost=0;')
# its no-op stub becomes a declaration: this test has its own definition below
sub('static void dcache_set_dirty(struct dcache_ent *e,uint32_t s) {(void)e;(void)s;}',
    'static void dcache_set_dirty(struct dcache_ent *e,uint32_t s);')
source += '#include "efs/write_extent.h"\n#define DCACHE_SHARDS 1\n#define DCACHE_SLOTS 64\n' \
    + ''.join(map(struct, ('dcache_init', 'unit_span', 'unit_ino', 'efs_append_stage'))) + r'''
static struct {pthread_mutex_t dirty_mu,idx_mu;struct efs_export export;} g_client={PTHREAD_MUTEX_INITIALIZER,PTHREAD_MUTEX_INITIALIZER,{0}};
static struct {int acceptors,exclusive;} pub_slots[1];
static uint64_t pub_wait_end_ms(void) {return 0;}
static int pub_get_locked(efs_ino_t i,int x,uint64_t end) {(void)i;(void)x;(void)end;return 0;}
static void pub_release(int slot) {(void)slot;}
static int unit_empty(efs_ino_t i,const struct unit_span *sp) {(void)i;(void)sp;return 0;}
int efs_chunk_size_valid(uint32_t cs) {return cs==128u*1024u;}
static unsigned g_unit_dead;static uint64_t g_unit_version;
static void dcache_index_set(uint64_t *m,uint32_t s) {(void)m;(void)s;}
static int dcache_take(struct dcache_ent *e,efs_ino_t ino,uint32_t ci,uint8_t *body,uint32_t len)
    {e->ino=ino;e->ci=ci;e->data=body;e->len=len;return EFS_OK;}
static void dcache_add_range(struct dcache_ent *e,uint32_t off,uint32_t n) {if(off+n>e->wend)e->wend=off+n;}
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s) {(void)s;e->dirty=1;}
static void dcache_apply_init(struct dcache_ent *e,const struct dcache_init *in)
    {dcache_set_dirty(e,0);dcache_pin_add(e);dcache_add_range(e,in->off,in->len);}
static void efs_rdcache_invalidate(efs_ino_t i,uint32_t c) {(void)i;(void)c;}
static void dcache_account_extra(efs_ino_t i,uint32_t c) {(void)i;(void)c;}
static void efs_client_append_staged(efs_ino_t i,uint64_t end) {(void)i;(void)end;}
static void efs_client_lock_dir(efs_ino_t i) {(void)i;}
static void efs_client_unlock_dir(efs_ino_t i) {(void)i;}
int efs_export_get_inode(struct efs_export *x,efs_ino_t i,struct efs_inode *o) {(void)x;(void)i;(void)o;return EFS_ERR_NOT_FOUND;}
int efs_export_set_size(struct efs_export *x,efs_ino_t i,uint64_t n) {(void)x;(void)i;(void)n;return 0;}
''' + '\n'.join(fn(w, n) for n in ('unit_range', 'efs_client_append_stage_leave', 'efs_dcache_drop_if_clean',
                                   'dcache_snapshot_done', 'efs_client_append_stage_enter',
                                   'efs_client_append_stage_commit')) + r'''
int main(void) {
    const efs_ino_t ino=61;const uint32_t cs=128u*1024u,ci=1;
    /* The failed write()'s entry: its upload is out. */
    struct dcache_ent *e=&slots[ci];
    *e=(struct dcache_ent){.ino=ino,.ci=ci,.data=calloc(1,cs),.len=cs,.wend=4096,.snapshots=1};
    assert(shared_take_back_chunk(ino,ci)==0&&e->taken_back&&g_taken_back==1); /* kept, marked */

    struct unit_ino unit={.ino=ino};
    uint8_t *body[2]={calloc(1,cs),calloc(1,cs)};
    struct dcache_ent *node[2]={calloc(1,sizeof(**node)),calloc(1,sizeof(**node))};
    uint64_t *own[2]={NULL,NULL};
    struct efs_append_stage p={.ino=ino,.size=4,.cs=cs,.count=2,.slot=-1,.unit=&unit,.body=body,.node=node,.own=own};
    int upload_out=1,rc=efs_client_append_stage_enter(&p);
    if(rc==EFS_ERR_AGAIN) { /* append_reserve_offset: the "reserve" flush waits for the upload, then enters again */
        dcache_snapshot_done(ino,ci);upload_out=0;
        rc=efs_client_append_stage_enter(&p);
    }
    assert(rc==EFS_OK);
    const uint32_t at=8192;
    efs_client_append_stage_commit(&p,(uint64_t)ci*cs+at,"BBBB"); /* the write() returns 4 */
    if(upload_out) dcache_snapshot_done(ino,ci);
    if(!e->ino) e=e->next; /* a fresh entry is chained behind the slot head */
    int held=e&&e->ino==ino&&e->ci==ci&&e->data&&!memcmp(e->data+at,"BBBB",4)&&e->dirty&&e->pin_held;
    printf("O_APPEND write() into a taken-back chunk returned 4: its bytes %s\n",
           held?"held, to be published":"GONE, nothing left to publish");
    return !held;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-taken-back-') as d:
    path = Path(d) / 'test.c'
    path.write_text(source)
    cmd = shlex.split(os.environ.get('CC', 'cc')) + shlex.split(os.environ.get('EXTRA_CFLAGS', ''))
    cmd += ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include'),
            '-Wno-unused-function', '-DHAS_HELPER=%d' % ns['ns']['HELPER'],
            '-DHAS_FORGET=%d' % ('efs_wb_error_forget(' in w),
            '-DARG_AT=' + (',owed' if 'wb_error_record_discarded(efs_ino_t ino, uint64_t' in w else '')]
    subprocess.run(cmd + [str(path), '-o', str(path.with_suffix(''))], check=True, timeout=120)
    sys.exit(subprocess.run([str(path.with_suffix(''))], timeout=60).returncode)
