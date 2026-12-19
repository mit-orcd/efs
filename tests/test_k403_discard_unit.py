#!/usr/bin/env python3
"""K403 unit: a description open at a below-size give-up sees one EIO, then success (the discard ends the error).

Slices the production dcache_identity_abandon and dcache_given_up_drop from WB_WRITE_SOURCE (default src/client/write.c)
and drives them with the D27 registry. Red on devel: the discard leaves the record unresolved."""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
w=Path(os.environ.get('WB_WRITE_SOURCE',root/'src/client/write.c')).read_text()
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
handles=csrc.hblock('efs_fuse','struct efs_file_handle {','\n};\n')+f[f.index('#define EFS_FILE_FH_TAG'):csrc.upto(f,'int virt_kind(')]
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
'''+registry+r'''
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
'''+entry+r'''
static struct dcache_ent slots[4];
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci) {(void)ino;return ci%4;}
static pthread_mutex_t *dcache_mu(uint32_t s) {(void)s;return &mu;}
static void dcache_ensure(void) {}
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
'''+function((root/'src/client/writer_state.c').read_text(),'efs_writer_state_report')+'\n'+function(w,'dcache_owed_clear_locked')+'\n'+function(w,'dcache_cycle_sent')+'\n'+function(w,'dcache_cycle_epoch')+'\n'+function(w,'dcache_cycle_verdict')+'\n'+function(w,'dcache_note_committed')+r'''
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
static int kill_unit_flag;
static int unit_kill(efs_ino_t ino,uint32_t ci,uint64_t *at,uint64_t *end) {(void)ino;(void)ci;(void)at;(void)end;return kill_unit_flag;}
static void putid_drop_snapshot(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t seq) {(void)ino;(void)ci;(void)gen;(void)seq;}
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int skip_dirty) {(void)skip_dirty;struct dcache_ent *e=&slots[ci%4];if(e->ino==ino&&e->ci==ci&&!e->stalled&&!e->snapshots&&!efs_writer_state_owned(e->writer))e->data=NULL;}
static int images_forgot;
static void dcache_forget_images(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;images_forgot++;} /* real: efs_rdcache_invalidate */
static void efs_client_map_opened(efs_ino_t ino) {(void)ino;}
'''+function(w,'dcache_newer_dirt')+'\n'+function(w,'dcache_identity_abandon')+'\n'+function(w,'dcache_given_up_drop')+'\n'+function(w,'dcache_snapshot_done_locked')+r'''
int main(void) {
    struct fuse_file_info d1={0};
    /* A description opens; a record is given up below the published size and its bytes are discarded. */
    assert(!efs_file_open(&d1,42));
    prepare_cycle(0,1,50);
    slots[0].object_gen=100;slots[0].object_seq=50;slots[0].wend=4096;slots[0].dirty=0;slots[0].snapshots=0;
    assert(wb_error_record_add(42));
    dcache_identity_abandon(42,0,100,50);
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
    dcache_identity_abandon(42,1,200,60); /* the give-up raises the latch itself (K403: at the EIO decision) */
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
    /* A dead unit's latch ends only once its given-up copy is gone (write.c, dcache_given_up_drop: "until the copies are
     * gone a write() must not patch them"). */
    static uint8_t copy_body[16];
    prepare_cycle(2,1,70);
    slots[2].object_gen=300;slots[2].object_seq=70;slots[2].wend=4096;slots[2].dirty=0;slots[2].snapshots=0;
    slots[2].data=copy_body;
    assert(wb_error_record_add(42));
    int forgot_before=images_forgot;
    kill_unit_flag=1;
    dcache_identity_abandon(42,2,300,70);
    kill_unit_flag=0;
    /* D128: the dead copy is still cached, so the latch stays up and read() serves nothing: every call EIO. The copy and
     * its read-cache images go at the next REPORT claim (report_drop_chunk), not here. */
    assert(efs_wb_inode_stalled(42) && slots[2].data!=NULL);
    assert(images_forgot==forgot_before);
    /* A noted give-up (a lost byte, K201): the description open at it sees one EIO, then success; the record is accounted (write.c dcache_identity_abandon). */
    struct fuse_file_info d3={0};
    assert(!efs_file_open(&d3,43));
    lost_noted=1;
    prepare_cycle(3,1,80);
    slots[3].object_gen=400;slots[3].object_seq=80;slots[3].wend=4096;slots[3].dirty=0;slots[3].snapshots=0;
    assert(wb_error_record_add(43));
    slots[3].ino=43;dcache_identity_abandon(43,3,400,80);
    lost_noted=0;
    assert(efs_file_sync_error(&d3,43,0,EFS_OK)==EFS_ERR_IO);
    assert(efs_file_sync_error(&d3,43,0,EFS_OK)==EFS_OK);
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
    command+=shlex.split(os.environ.get('WB_RUNTIME_CFLAGS',''))
    subprocess.run(command+[str(path),'-o',str(path.with_suffix(''))],check=True)
    subprocess.run([str(path.with_suffix(''))],check=True)
