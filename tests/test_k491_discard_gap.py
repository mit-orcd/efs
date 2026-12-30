#!/usr/bin/env python3
"""K491: report_drop_chunk() and shared_take_back_chunk() judged a chunk under the slot lock, let go, and dropped it under a second hold.

A write() of the chunk fits between the two. Sliced: the production report_drop_chunk() and dcache_drop_locked(), with
the K403 unit's error registry and fsync() check. The write() runs at the first release of the slot lock inside
report_drop_chunk(), wherever that is: an entry committed with nothing left to publish, the lost byte inside the chunk
("settled") or before it ("past"), filled (a) by a write() or (b) by one whose PUT landed and is not reported. The bytes
must be held afterwards in all 8 cases (before: all dropped, 4 of them with fsync() answering 0)."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
k403 = (root / 'tests/test_k403_discard_unit.py').read_text()
ns = {'__file__': str(root / 'tests/test_k403_discard_unit.py')}
exec(k403.split('with tempfile.TemporaryDirectory')[0], ns)
source, w, fn = ns['source'], ns['w'], ns['function']

stub = source[source.index('static void dcache_drop_locked('):source.index('\n', source.index('static void dcache_drop_locked('))]
source = source.replace(stub, 'static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int skip_dirty);')
source = source.replace('static struct dcache_ent slots[4];', 'static struct { struct dcache_ent e[4]; } g_dcache;\n'
                        '#define slots g_dcache.e')
source = source.replace('int main(void) {\n    if(unseen())', 'int k403_main(void) {\n    if(unseen())')
drop = (fn(w, 'dcache_drop_held') + '\n' if 'dcache_drop_held(' in w else '') + fn(w, 'dcache_drop_locked')
source += r'''
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s) {(void)s;e->on_dirty=0;}
static void dcache_dirty_link(struct dcache_ent *e,uint32_t s) {(void)e;(void)s;}
static void dcache_uncount_extra(efs_ino_t ino) {(void)ino;}
int efs_writer_state_free(struct efs_writer_state *s) {assert(!s);return 0;}
void efs_buf_metadata_free(void *p,uint32_t n) {(void)n;free(p);}
static void putid_drop(efs_ino_t i,uint32_t c,uint64_t g) {(void)i;(void)c;(void)g;}
static void export_forget_unreported(efs_ino_t i,uint32_t c) {(void)i;(void)c;}
/* K625: no give-back here, so report_drop_chunk() never takes its keep-below arm. */
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s) {(void)e;(void)s;}
static unsigned g_taken_back;
static void (*in_gap)(void);
static int gap_unlock(pthread_mutex_t *m) {
    int rc=pthread_mutex_unlock(m);
    void (*f)(void)=in_gap;
    if(f&&m==dcache_mu(dcache_slot(61,1))) {in_gap=NULL;f();}
    return rc;
}
''' + fn(w, 'dcache_unpublished') + '\n' + fn(w, 'dcache_keep_on_drop') + '\n' + '#define pthread_mutex_unlock gap_unlock\n' \
    + drop + '\n' + fn(w, 'report_drop_chunk') + '\n' + fn(w, 'shared_take_back_chunk') + r'''
#undef pthread_mutex_unlock
static uint32_t the_ci;
static efs_ino_t the_ino;
static void gap_write(void) {
    struct dcache_ent *e=&slots[the_ci];
    if(!e->data) /* dropped already: a write() makes its entry anew */
        *e=(struct dcache_ent){.ino=the_ino,.ci=the_ci,.data=malloc(131072),.len=131072};
    memcpy(e->data,"NEW",3);e->dirty=1;e->wend=3;e->pin_held=1;
}
static void gap_write_landed(void) {
    struct dcache_ent *e=&slots[the_ci];
    gap_write();
    e->dirty=0;e->object_gen=900;e->object_seq=9; /* stored by the members, no REPORT yet */
}
static int drop_case(const char *name,int past,void (*what)(void),uint32_t wend) {
    efs_ino_t ino=the_ino=61;
    struct fuse_file_info d={0};
    assert(!efs_file_open(&d,ino));
    the_ci=1;standing=past?4096:131072+4096;
    struct dcache_ent *e=&slots[the_ci];
    *e=(struct dcache_ent){.ino=ino,.ci=the_ci,.data=malloc(131072),.len=131072,.wend=wend,
        .object_gen=500,.committed_object=500,.object_seq=5,.committed_seq=5,.pin_held=1};
    uint32_t chunks=0,kept=0;uint64_t bytes=0;
    in_gap=what;
    int rc=report_drop_chunk(ino,the_ci,0,&chunks,&bytes,&kept);
    assert(!in_gap); /* the write() ran */
    int held=e->ino==ino&&e->data&&!memcmp(e->data,"NEW",3);
    int sync=sync_of(&d,ino);
    printf("%s, %s, committed wend=%u: report_drop_chunk=%d, new bytes %s, next fsync() %s\n",name,
        past?"past":"settled",wend,rc,held?"held":"GONE",sync==EFS_OK?"0":sync==EFS_ERR_IO?"EIO":"?");
    efs_file_close(&d);standing=UINT64_MAX;efs_wb_error_forget(ino);
    free(e->data);memset(e,0,sizeof(*e));
    return !held;
}
/* The same shape in shared_take_back_chunk(): at a PUT's end the mark of a failed write() is cleared under the lock,
 * and from then on a new write() of the chunk is let in. */
static int take_back_case(const char *name,void (*what)(void)) {
    the_ino=61;the_ci=1;
    struct dcache_ent *e=&slots[the_ci];
    *e=(struct dcache_ent){.ino=the_ino,.ci=the_ci,.data=malloc(131072),.len=131072,.taken_back=1};
    g_taken_back=1;
    in_gap=what;
    int rc=shared_take_back_chunk(the_ino,the_ci);
    assert(!in_gap&&!g_taken_back);
    int held=e->ino==the_ino&&e->data&&!memcmp(e->data,"NEW",3);
    printf("%s, take-back: shared_take_back_chunk=%d, new bytes %s\n",name,rc,held?"held":"GONE");
    free(e->data);memset(e,0,sizeof(*e));
    return !held;
}
int main(void) {
    int lost=0;
    for(int past=0;past<2;past++)
        for(uint32_t wend=0;wend<=4096;wend+=4096) {
            lost+=drop_case("(a) write() in the gap",past,gap_write,wend);
            lost+=drop_case("(b) write(), PUT landed",past,gap_write_landed,wend);
        }
    lost+=take_back_case("(a) write() in the gap",gap_write);
    lost+=take_back_case("(b) write(), PUT landed",gap_write_landed);
    printf("%d of 10 cases drop a write() that returned\n",lost);
    return lost!=0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-gap-') as d:
    path = Path(d) / 'test.c'
    path.write_text(source)
    cmd = shlex.split(os.environ.get('CC', 'cc')) + shlex.split(os.environ.get('EXTRA_CFLAGS', ''))
    cmd += ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include'),
            '-Wno-unused-function', '-DHAS_HELPER=%d' % ns['HELPER'], '-DHAS_FORGET=%d' % ('efs_wb_error_forget(' in w),
            '-DARG_AT=' + (',owed' if 'wb_error_record_discarded(efs_ino_t ino, uint64_t' in w else '')]
    subprocess.run(cmd + [str(path), '-o', str(path.with_suffix(''))], check=True)
    sys.exit(subprocess.run([str(path.with_suffix(''))], timeout=60).returncode)
