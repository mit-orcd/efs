#!/usr/bin/env python3
"""K403 unit: a description open at a below-size give-up sees one EIO, then success (the discard ends the error).

Slices the production registry, dcache_identity_abandon and dcache_given_up_drop from WB_WRITE_SOURCE (default
src/client/write.c) and drives them the way the three give-up sites do. Red on devel: the record stays unresolved."""
import dcache_own
from pathlib import Path
import os,re,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
w=Path(os.environ.get('WB_WRITE_SOURCE',root/'src/client/write.c')).read_text()
# K459: the record report_drop_chunk makes for what it discards.
DROP=re.search(r'if \(wend(?: && settled)?\)[^\n]*\n\s+(wb_error_record_\w+)\(ino\);', w).group(1) # the given-up copy's
HELPER='wb_error_record_discarded(' in w # devel has none: its sites only add, and the unseen cells below show what it returns
if HELPER: assert len(re.findall(r'(?:int|uint64_t) owed = wb_error_record_add\([^;]+;\s+if \(!dcache_identity_abandon\([^;]+?&& owed\)\s+wb_error_record_discarded\(', w))==3, 'the three give-up sites must be add, abandon, helper'
# K403 (c): a write() adds no dirt while the latch is up. efs_client_write refuses first (write.c, the stalled check
# before any cache work); this pins that guard as the first statement of the write entry (source pin, the cache is not
# sliced here).
def _write_entry_body(text):
    m=re.search(r'^int efs_client_write\(efs_ino_t ino[^\n]*\n\{', text, re.M)
    assert m, 'efs_client_write not found'
    return text[m.end():text.index('\n}', m.end())]
_wbody=_write_entry_body(w)
_guard=_wbody.index('efs_wb_inode_stalled(ino)')
_first_work=min([i for i in (_wbody.find('dcache_'),_wbody.find('efs_writer_state_'),_wbody.find('efs_client_unit_begin')) if i>=0]+[len(_wbody)])
assert _guard < _first_work, 'the latch guard must come before any cache work in efs_client_write'
assert 'return EFS_ERR_IO' in _wbody[_guard:_guard+80], 'the stalled guard must answer EIO'
# K403 PUT bound (source pin, not a behaviour test): a given-up PUT that never answers ends by EFS_IO_TIMEOUT_MS (30 s,
# include/efs/common.h). Direct: the member sockets carry SO_RCVTIMEO of it (node_cache.c). Pipe: the batch deadline is
# now + EFS_IO_TIMEOUT_MS, capped by the caller's outer deadline (write.c, pipe PUT). The REPORT budget (write.c 3848,
# 8 s) is not the PUT's bound.
_nc=(Path(root)/'src/client/node_cache.c').read_text()
assert _nc.count('efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);')>=2, 'member sockets must carry the 30 s receive timeout'
assert 'deadline_ms = (int64_t)report_clock_ms() + EFS_IO_TIMEOUT_MS;' in w, 'pipe PUT deadline must be EFS_IO_TIMEOUT_MS'
f=csrc.module('efs_fuse')
def function(text,name):
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',text,re.M)
    if not m: raise RuntimeError(name)
    return text[m.start():text.index('\n}',m.end())+2]
registry=w[w.index('#define WB_ERROR_BUCKETS'):w.index('static void dcache_cycle_sent(struct efs_chunk_rec *r, uint64_t seq);')]
# Geometry seams are unrelated to the D27 registry. They now delegate to
# client_internal.h and must not be copied into this minimal registry TU.
for name in ('data_chunk_size',):
    registry = registry.replace(function(w, name), '')
entry=w[w.index('struct dcache_ent {'):w.index('\n};',w.index('struct dcache_ent {'))+3]
seq=(root/'src/client/client_internal.h').read_text()
seq=seq[seq.index('#define EFS_READ_SEQ_CURSORS'):seq.index('/* Begin a request on an open file')]
handles=seq+csrc.hblock('efs_fuse','struct efs_file_handle {','\n};\n')+f[f.index('#define EFS_FILE_FH_TAG'):csrc.upto(f,'int virt_kind(')]
source=r'''
#if defined(__clang__)
#pragma clang diagnostic ignored "-Wunused-function" /* the copied D27 helpers this scenario does not call */
#endif
#pragma GCC diagnostic ignored "-Wunused-function"
#include "efs/protocol.h"
#include "efs/metadata.h"
#include "efs/wb_recovery.h"
#include "efs/writer_state.h"
#include <pthread.h>
#include <stdlib.h>
#include <stdio.h>
#include <assert.h>
#include <stdint.h>
#include <string.h>
/* The lost byte the published-size table holds (ops.c), set by hand here. */
static uint64_t standing=UINT64_MAX;
static uint64_t efs_client_lost_byte(efs_ino_t ino) {(void)ino;return standing;}
static int allocation_failure;
static void *test_calloc(size_t n,size_t z) {
    if(allocation_failure) return NULL;
    return calloc(n,z);
}
#define calloc test_calloc
'''+registry+'#define DROP_RECORD '+DROP+'\n'+r'''
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
'''+entry+dcache_own.block(w)+r'''
static void dcache_note_dirty_bytes(int64_t n){(void)n;}
static struct dcache_ent slots[4];
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci) {(void)ino;return ci%4;}
static pthread_mutex_t *dcache_mu(uint32_t s) {(void)s;return &mu;}
static void dcache_ensure(void) {}
static void efs_client_row_committed(efs_ino_t i,uint32_t c) {(void)i;(void)c;} /* K485 */
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci) {
    return slots[s].ino==ino&&slots[s].ci==ci?&slots[s]:NULL;
}
static void dcache_pin_add(struct dcache_ent *e) {if(e->pin_held||!e->ino)return;e->pin_held=1;}
static void dcache_pin_release(struct dcache_ent *e) {if(!e->pin_held||e->stalled||e->snapshots)return;e->pin_held=0;}
void efs_buf_free(void *p,uint32_t n) {(void)n;free(p);}
void efs_buf_pressure_progress(void) {}
void efs_buf_pressure_renew(void) {}
static int dcache_body_to_rdcache(struct dcache_ent *e,uint8_t **p,uint32_t *n) {
    (void)e;(void)p;(void)n;return 0;
}
static void dcache_img_to_rdcache(efs_ino_t ino,uint32_t ci,uint8_t *p,uint32_t n) {
    (void)ino;(void)ci;(void)n;free(p);
}
/* K208: the newest epoch a reply showed this mount; 0 = none. */
static uint64_t shown;static int shown_rc;
static int efs_client_epoch_seen(efs_ino_t ino,uint64_t *e) {assert(ino==42);*e=shown;return shown_rc;}
'''+function((root/'src/client/writer_state.c').read_text(),'efs_writer_state_report')+'\n'+function(w,'dcache_cycle_sent')+'\n'+function(w,'dcache_cycle_epoch')+'\n'+function(w,'dcache_cycle_verdict')+'\n'+function(w,'dcache_note_committed')+r'''
#include <fcntl.h>
struct fuse_file_info {uint64_t fh;int flags;};
'''+handles+r'''
static int virtual_refs,virtual_closed;
static void vq_open_size(efs_ino_t ino,size_t len,int delta) {(void)ino;(void)len;virtual_refs+=delta;}
static void vq_closed(efs_ino_t ino) {(void)ino;virtual_closed++;}
static void prepare_cycle(uint32_t ci,uint64_t mutation,uint64_t seq) {
    struct dcache_ent *e=&slots[ci];
    e->ino=42;e->ci=ci;e->mutation=mutation;e->object_seq=seq;
    e->object_gen=100+ci;e->pending_seq=seq;e->pending_sent=0;
    e->pending_cycle=(struct efs_wb_cycle_state){.operation=mutation,
        .generation=7,.epoch=2,.spans=1,.valid=1};
}
static void send_cycle(uint32_t ci,uint64_t seq) {
    struct efs_chunk_rec r={.ino=42,.chunk_index=ci};
    dcache_cycle_sent(&r,seq);
}
/* K208: rounds refused on a row with no generation (it shows epoch 0), rebased at `rebased` and judged with the newest
 * shown epoch `rebased + risen`. Returns the round the cycle stalls at, 0 for none. */
static unsigned k208_rounds(unsigned rounds,uint64_t rebased,uint64_t risen,int rc) {
    struct efs_chunk_entry none={0};
    memset(&slots[3],0,sizeof(slots[3]));shown_rc=rc;
    for(unsigned i=0;i<rounds;i++) {
        uint64_t at=rebased+i*risen;
        prepare_cycle(3,1,3000+i);
        slots[3].pending_cycle=(struct efs_wb_cycle_state){.operation=1,.epoch=at,.valid=1};
        send_cycle(3,3000+i);shown=at+risen;
        if(rc!=EFS_OK)shown+=50;
        if(dcache_cycle_verdict(42,3,&none,3000+i))return i+1;
    }
    return 0;
}
static pthread_mutex_t g_unit_mu=PTHREAD_MUTEX_INITIALIZER;
static void dcache_given_up_drop(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq);
static uint32_t data_chunk_size(void) {return 128u*1024u;} /* EFS_DEFAULT_CHUNK_SIZE, as efs_client_chunk_size() gives */
static int lost_noted;
static int efs_client_lost_note(efs_ino_t ino,uint64_t at,uint64_t end) {(void)ino;(void)at;(void)end;return lost_noted;}
static int unit_kill(efs_ino_t ino,uint32_t ci,uint64_t *at,uint64_t *end) {(void)ino;(void)ci;(void)at;(void)end;return 0;}
static void putid_drop_snapshot(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t seq) {(void)ino;(void)ci;(void)gen;(void)seq;}
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int skip_dirty) {(void)skip_dirty;struct dcache_ent *e=&slots[ci%4];if(e->ino==ino&&e->ci==ci&&!e->stalled&&!e->snapshots&&!efs_writer_state_owned(e->writer))e->data=NULL;}
static int images_forgot;
static void dcache_forget_images(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;images_forgot++;} /* real: efs_rdcache_invalidate */
static void efs_client_map_opened(efs_ino_t ino) {(void)ino;}
'''+function(w,'dcache_identity_abandon')+'\n'+function(w,'dcache_given_up_drop')+'\n'+function(w,'dcache_snapshot_done_locked')+r'''
/* The body of the three give-up sites (pinned above). */
static void give_up_after(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t seq,struct fuse_file_info *between) {
    uint64_t owed=wb_error_record_add(ino);
    if(between) assert(efs_file_sync_error(between,ino,0,EFS_OK)==EFS_ERR_IO); /* another descriptor's fsync() */
#if HAS_HELPER
    if(!dcache_identity_abandon(ino,ci,gen,seq)&&owed) wb_error_record_discarded(ino ARG_AT);
#else
    (void)dcache_identity_abandon(ino,ci,gen,seq);(void)owed;
#endif
}
static void give_up(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t seq) {give_up_after(ino,ci,gen,seq,NULL);}
static int sync_of(struct fuse_file_info *d,efs_ino_t ino) {return efs_file_sync_error(d,ino,0,EFS_OK);}
static int said(const char *what,int got,int want) {
    if(got!=want) fprintf(stderr,"unseen: %s: got %d, want %d\n",what,got,want);
    return got!=want;
}
static void lose_one(efs_ino_t ino) {
    prepare_cycle(0,1,90);
    slots[0].ino=ino;slots[0].object_gen=500;slots[0].object_seq=90;slots[0].wend=4096;slots[0].dirty=0;slots[0].snapshots=0;
    give_up(ino,0,500,90);
}
/* A loss nobody has been told of goes to every description opened before the first report, once each (errseq SEEN). */
static int unseen(void) {
    struct fuse_file_info a={0},b={0},c={0},d={0},e={0};
    int bad=0;
    lose_one(44); /* nothing open */
    assert(!efs_file_open(&a,44)&&!efs_file_open(&b,44));
    bad+=said("first fsync of a description opened after an unreported loss",sync_of(&a,44),EFS_ERR_IO);
    bad+=said("its second fsync",sync_of(&a,44),EFS_OK);
    bad+=said("a second description opened before the report",sync_of(&b,44),EFS_ERR_IO);
    bad+=said("its second fsync",sync_of(&b,44),EFS_OK);
    assert(!efs_file_open(&c,44));
    bad+=said("opened after the report",sync_of(&c,44),EFS_OK);
    efs_file_close(&a);efs_file_close(&b);efs_file_close(&c);
    bad+=said("node freed once reported",g_wb_errors[44%WB_ERROR_BUCKETS]!=NULL,0);
    assert(!efs_file_open(&d,45));
    lose_one(45); /* d has made no call yet */
    assert(!efs_file_open(&e,45));
    bad+=said("new open while the open description was not told",sync_of(&e,45),EFS_ERR_IO);
    bad+=said("the description open at the loss",sync_of(&d,45),EFS_ERR_IO);
    bad+=said("then 0",sync_of(&d,45),EFS_OK);
    efs_file_close(&d);efs_file_close(&e);
    /* One loss, one EIO: an fsync() between the record and its discard is that EIO. */
    struct fuse_file_info f={0},g={0},h={0};
    assert(!efs_file_open(&f,47)&&!efs_file_open(&g,47));
    prepare_cycle(0,1,90);
    slots[0].ino=47;slots[0].object_gen=500;slots[0].object_seq=90;slots[0].wend=4096;slots[0].dirty=0;slots[0].snapshots=0;
    give_up_after(47,0,500,90,&f);
    bad+=said("the descriptor told before the discard, again",sync_of(&f,47),EFS_OK);
    bad+=said("the other open descriptor",sync_of(&g,47),EFS_ERR_IO);
    bad+=said("then 0 on it",sync_of(&g,47),EFS_OK);
    assert(!efs_file_open(&h,47));
    bad+=said("opened after the discard",sync_of(&h,47),EFS_OK);
    efs_file_close(&f);efs_file_close(&g);efs_file_close(&h);
    /* K459: past the published size, nobody told and nobody open; the byte then ends. The loss is still one EIO. */
    struct fuse_file_info i={0};
    lost_noted=1;standing=0;
    lose_one(48);
    lost_noted=0;standing=UINT64_MAX;
    wb_loss_ended(48);
    assert(!efs_file_open(&i,48));
    bad+=said("opened after an unreported loss that ended",sync_of(&i,48),EFS_ERR_IO);
    bad+=said("then 0",sync_of(&i,48),EFS_OK);
    efs_file_close(&i);
    /* K459: the discard of a chunk behind a standing give-up is the same loss: whoever was told is not told again. */
    struct fuse_file_info j={0},k={0};
    assert(!efs_file_open(&j,49)&&!efs_file_open(&k,49));
    lost_noted=1;standing=0;
    lose_one(49);
    bad+=said("told of the give-up",sync_of(&j,49),EFS_ERR_IO);
    DROP_RECORD(49);
    lost_noted=0;standing=UINT64_MAX;
    wb_loss_ended(49);
    bad+=said("not again after the discard",sync_of(&j,49),EFS_OK);
    bad+=said("the other, one EIO",sync_of(&k,49),EFS_ERR_IO);
    bad+=said("then 0",sync_of(&k,49),EFS_OK);
    efs_file_close(&j);efs_file_close(&k);
#if HAS_FORGET
    lose_one(46);
    bad+=said("node kept while unreported",g_wb_errors[46%WB_ERROR_BUCKETS]!=NULL,1);
    efs_wb_error_forget(46); /* the file is deleted */
    bad+=said("node freed with the file",g_wb_errors[46%WB_ERROR_BUCKETS]!=NULL,0);
#endif
    return bad;
}
int main(void) {
    if(unseen()) return 1;
    struct fuse_file_info d1={0};
    /* A description opens; a record is given up below the published size and its bytes are discarded. */
    assert(!efs_file_open(&d1,42));
    prepare_cycle(0,1,50);
    slots[0].object_gen=100;slots[0].object_seq=50;slots[0].wend=4096;slots[0].dirty=0;slots[0].snapshots=0;
    give_up(42,0,100,50);
    /* One EIO for the description open at the give-up, then success: the discard ends the error. */
    assert(efs_file_sync_error(&d1,42,0,EFS_OK)==EFS_ERR_IO);
    assert(efs_file_sync_error(&d1,42,0,EFS_OK)==EFS_OK);
    assert(!efs_wb_inode_stalled(42));
    efs_file_close(&d1);
    assert(!g_wb_errors[42%WB_ERROR_BUCKETS]);
    /* A PUT of the given-up chunk is in flight when the give-up lands and then fails: the error must still end. */
    struct fuse_file_info d2={0};
    assert(!efs_file_open(&d2,42));
    prepare_cycle(1,1,60);
    slots[1].object_gen=200;slots[1].object_seq=60;slots[1].wend=4096;slots[1].dirty=0;slots[1].snapshots=1;slots[1].snap_seq=60;
    give_up(42,1,200,60);
    pthread_mutex_lock(dcache_mu(1));
    int drop=dcache_snapshot_done_locked(&slots[1]);
    pthread_mutex_unlock(dcache_mu(1));
    int prc=EFS_ERR_IO;                          /* the PUT failed; the caller's drop rule (write.c, the snapshot done path) */
    drop = drop && (prc == EFS_OK || !slots[1].dirty);
    assert(drop==1);
    dcache_given_up_drop(42,1,200,60);
    assert(efs_file_sync_error(&d2,42,0,EFS_OK)==EFS_ERR_IO);
    assert(efs_file_sync_error(&d2,42,0,EFS_OK)==EFS_OK);
    assert(!efs_wb_inode_stalled(42));
    efs_file_close(&d2);
    /* A noted give-up (a lost byte past the published size, K201) is unchanged: EIO until a truncate removes it. */
    struct fuse_file_info d3={0};
    assert(!efs_file_open(&d3,43));
    lost_noted=1;standing=4096;
    prepare_cycle(3,1,80);
    slots[3].object_gen=400;slots[3].object_seq=80;slots[3].wend=4096;slots[3].dirty=0;slots[3].snapshots=0;
    slots[3].ino=43;give_up(43,3,400,80);
    lost_noted=0;
    assert(efs_file_sync_error(&d3,43,0,EFS_OK)==EFS_ERR_IO);
    assert(efs_file_sync_error(&d3,43,0,EFS_OK)==EFS_ERR_IO);
    standing=UINT64_MAX;efs_wb_loss_cleared(43);
    assert(!efs_wb_inode_stalled(43));
    efs_file_close(&d3);
    puts("K403 unit: below-size discard ends the error after one EIO PASS");
    return 0;
}

'''
source=source.replace('#include <stdint.h>','#include <stdint.h>\n#include <errno.h>')
with tempfile.TemporaryDirectory(prefix='efs-wb-runtime-') as directory:
    path=Path(directory)/'test.c';path.write_text(source)
    command=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-O1','-g','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include')]
    command+=['-DARG_AT='+(',owed' if 'wb_error_record_discarded(efs_ino_t ino, uint64_t' in w else ''),'-DHAS_HELPER=%d'%HELPER,'-DHAS_FORGET=%d'%('efs_wb_error_forget(' in w),'-Wno-unused-function']+shlex.split(os.environ.get('WB_RUNTIME_CFLAGS',''))
    subprocess.run(command+[str(path),'-o',str(path.with_suffix(''))],check=True)
    subprocess.run([str(path.with_suffix(''))],check=True)
