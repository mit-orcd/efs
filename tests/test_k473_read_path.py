#!/usr/bin/env python3
"""K473: read() beside a writer that never pauses. The production read path (efs_client_read_open,
efs_client_read_refs, client_read_run, the fetch) on the real PUT windows (put_window.c, progress.c), with a model
map, fetch and writer's cache taken over from test_k185_read.py.

A chunk the cache serves does not wait; a miss waits only for the windows open at it, never for later ones; a fetch
in the gap between the map naming an object and its PUT landing is read again, never answered with zeros.
EFS_TEST_TSAN=1 runs it under TSan.
"""
from pathlib import Path
import os
import shlex
import subprocess
import sys
import tempfile

from k559_stubs import STUB, DEADLINE, NOW
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
k185 = (root / 'tests/test_k185_read.py').read_text()
g = {'__file__': str(root / 'tests/test_k185_read.py'), '__name__': 'k185'}
exec(k185[:k185.index("with tempfile.TemporaryDirectory(prefix='efs-k185-read-')")], g)
read, fn = g['read'], g['fn']


def swap(s, start, end, new):
    a = s.index(start)
    return s[:a] + new + s[s.index(end, a):]


code = g['code'][:g['code'].index('int main(void){')]
code = code.replace(NOW, '')  # this file links progress.c, whose clock it is
# The writer's cache: a chunk it holds is served while unpublished, or while the map still names its generation.
a = code.index('int efs_dcache_copy_unpub(')  # K185's holds nothing
code = code[:a] + code[code.index('\n', a) + 1:]
a = code.index('int efs_client_map_snapshot(')
code = code[:a] + 'static int snap_rc,fetches;static int snap_answer(void){fetches++;return snap_rc;}\nint efs_client_map_snapshot(efs_ino_t i,uint32_t a,uint32_t b,uint64_t*k){(void)i;memset(k,0,(b-a)*sizeof(*k));return snap_answer();}\n' + code[code.index('\n', a) + 1:]
code = swap(code, 'int efs_dcache_copy(efs_ino_t i', 'int efs_rdcache_copy(', r'''static struct { int have, unpub, spans; uint8_t byte, gen; } ent[4];
int efs_dcache_copy_unpub(efs_ino_t i,uint32_t ci,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)o;if(!ent[ci].have)return -1;memset(p,ent[ci].byte,n);return 0;}
static int look(uint32_t ci){return ent[ci].have&&!ent[ci].spans&&(ent[ci].unpub||(map[ci].have&&ent[ci].gen==map[ci].gen));}
int efs_dcache_copy(efs_ino_t i,uint32_t ci,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)o;if(!look(ci))return -1;memset(p,ent[ci].byte,n);return 0;}
''')
code = code.replace('#define READ_TIMED(i) struct {unsigned rounds;} timing={0};(void)timing\n', '').replace('#define efs_wait_cancelled() 0\n', '')
a = code.index('static int read_wait_misses(efs_ino_t i')  # K185's no-window stubs: this file takes the real ones
code = code[:a] + code[code.index('#define READ_CHANGED 2\n', a) + len('#define READ_CHANGED 2\n'):]
code = code.replace('#include "client_internal.h"', '#include "client_internal.h"\n#include "put_window.h"\n#include <pthread.h>\n#include <time.h>\n#include <unistd.h>')
# The worker: the cache, then the map's object. lose: fetches that find the object replaced; landed: its PUT is done.
code = swap(code, 'static void get_pool_run(', 'static uint64_t put_key;', r'''static int lose, lose_moves, not_landed[4], gap, gone, apart, collide; static uint64_t stepped, spend; static pthread_t lander;
static void*land(void*a){struct chunk_get_job*j=a;usleep(50000);__atomic_store_n(&not_landed[j->ci],0,__ATOMIC_RELEASE);put_win_close(j->ino,j->ci);free(j);return NULL;}
static void get_pool_run(struct chunk_get_job*j,uint32_t n){demand_runs++;for(uint32_t i=0;i<n;i++){uint32_t ci=j[i].ci;fetches++;
 if(apart>>ci&1){apart&=~(1<<ci);struct chunk_get_job*c=malloc(sizeof(*c));*c=j[i];not_landed[ci]=1;put_win_open(j[i].ino,ci,7);pthread_create(&lander,NULL,land,c);pthread_detach(lander);stepped+=9000;j[i].rc=EFS_ERR_NOT_FOUND;return;}
 if(gone){gone=0;put_win_open(j[i].ino,ci,8);put_win_close(j[i].ino,ci);j[i].rc=EFS_ERR_NOT_FOUND;continue;}
 if(!efs_dcache_copy(j[i].ino,ci,0,j[i].chunk,CS)){j[i].rc=EFS_OK;continue;}
 if(gap){gap=0;struct chunk_get_job*c=malloc(sizeof(*c));*c=j[i];not_landed[ci]=1;put_win_open(j[i].ino,ci,7);pthread_create(&lander,NULL,land,c);}
 if(collide){static uint64_t seq=1000;put_win_open(j[i].ino,256,++seq);put_win_close(j[i].ino,256);}
 if(lose>0){lose--;stepped+=spend;if(lose_moves){srv.gen[ci]++;map[ci].gen=srv.gen[ci];}j[i].rc=EFS_ERR_NOT_FOUND;continue;}
 if(__atomic_load_n(&not_landed[ci],__ATOMIC_ACQUIRE)){j[i].rc=EFS_ERR_NOT_FOUND;continue;}
 memset(j[i].chunk,map[ci].have?map[ci].gen:0,CS);j[i].rc=EFS_OK;}}
''')

extra = '__thread int efs_client_read_right;\n' + fn(read, 'int efs_client_read_open(') + fn(read, 'int efs_client_read_refs(')
if 'static int read_wait_misses(' in read:  # the fix's helpers
    code_helpers = (fn(read, 'static uint64_t rdcache_map_gen(') + fn(read, 'static int read_wait_misses(') +
                    fn(read, 'static int read_lost_fetch(') + '#define READ_CHANGED 2\n')
    probe = ('static int looked;\nint efs_dcache_probe_mark(efs_ino_t i,uint32_t ci,uint32_t o,uint32_t n,uint64_t*mark){(void)i;(void)o;(void)n;'
             'if(look(ci))return 0;*mark=put_win_mark();__atomic_store_n(&looked,1,__ATOMIC_RELEASE);return -1;}\n')
    # read.c's own clock only: each look is a second later, so its 8 s bound needs no 8 s
    probe += ('static __thread uint64_t t_lost_since;static __thread uint32_t t_lost_ci;static uint64_t read_now(void){return stepped+=1000;}\n#define efs_wait_now_ms read_now\n'
              'static int cancel_after,rounds_seen;static uint64_t deadline_at;static int read_cancelled(void){return cancel_after&&++rounds_seen>cancel_after;}\n#define efs_wait_cancelled read_cancelled\n#define efs_client_rpc_past_deadline() (deadline_at&&stepped>=deadline_at)\n')
    a_ = read.index('struct read_timing {'); probe += read[a_:read.index('= {(ino), efs_wait_now_ms(), 0}', a_)] + '= {(ino), efs_wait_now_ms(), 0}\n'
    code = code.replace('static int client_read_run(', probe + code_helpers + 'static int client_read_run(', 1)

code += r'''
static int kept_view;
static int read_open_view(efs_ino_t i,uint64_t o,size_t n,struct efs_inode*r,int*leased){(void)o;(void)n;*leased=0;
 if(efs_client_read_right&&kept_view)efs_client_read_right=2;
 memset(r,0,sizeof(*r));r->ino=i;r->size=cli.size;r->content_epoch=cli.epoch;return EFS_OK;}
static int rdcache_ready(efs_ino_t i,uint32_t c,uint32_t n){(void)i;(void)c;(void)n;return 1;}
int efs_dcache_has(efs_ino_t i,uint32_t c){(void)i;return ent[c].have;}
void*efs_rdcache_pin(efs_ino_t i,uint32_t c,uint32_t n,int single,const uint8_t**d){
 static uint8_t b[CS];(void)i;(void)c;(void)n;(void)single;*d=b;return b;}
void efs_rdcache_unpin(void*p){(void)p;}
''' + extra + r'''
static uint64_t deadline;
uint64_t efs_net_deadline_ms(void){return deadline;}
void efs_buf_pressure_progress(void){}
static uint64_t now_ms(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;}
/* A writer that never pauses: at least one window of (ino, ci) is open while it runs; each is newer than the last. */
static int churn;
static struct { efs_ino_t ino; uint32_t ci; int stop, opened; pthread_t th; } wr[2];
/* after_look: the writers open only once the read has its mark, so no window of theirs is one it must wait for,
 * however late the reading thread runs; the first window closes only after each has opened one (late). */
static int after_look, busy_done, late;
static void*writer(void*a){int k=(int)(intptr_t)a;uint64_t seq=100;
 while(after_look&&!__atomic_load_n(&looked,__ATOMIC_ACQUIRE)&&!__atomic_load_n(&wr[k].stop,__ATOMIC_ACQUIRE))usleep(200);
 while(!__atomic_load_n(&wr[k].stop,__ATOMIC_ACQUIRE)){usleep(2000);put_win_open(wr[k].ino,wr[k].ci,++seq);
  if(churn)put_win_close(wr[k].ino,wr[k].ci);else __atomic_add_fetch(&wr[k].opened,1,__ATOMIC_RELEASE);}
 for(int n=0;n<wr[k].opened+churn;n++)put_win_close(wr[k].ino,wr[k].ci);
 return NULL;}
/* The window open when the read enters closes after 50 ms; the writer's later ones go on. */
static pthread_t closer;static efs_ino_t first_ino;static unsigned first_mask;
static int first_closed,writers_n;
static int opened_each(void){int min=__atomic_load_n(&wr[0].opened,__ATOMIC_ACQUIRE);
 for(int k=1;k<writers_n;k++){int n=__atomic_load_n(&wr[k].opened,__ATOMIC_ACQUIRE);if(n<min)min=n;}return min;}
static void*close_first(void*a){(void)a;
 while(after_look&&!opened_each()&&!__atomic_load_n(&busy_done,__ATOMIC_ACQUIRE))usleep(200);
 late=after_look?opened_each():0;usleep(50000);__atomic_store_n(&first_closed,1,__ATOMIC_RELEASE);for(uint32_t c=0;c<4;c++)if(first_mask&1u<<c){__atomic_store_n(&not_landed[c],0,__ATOMIC_RELEASE);put_win_close(first_ino,c);}return NULL;}
static void busy_start(efs_ino_t ino,unsigned mask,int writers){first_closed=looked=busy_done=late=0;writers_n=writers;first_ino=ino;first_mask=mask;
 for(uint32_t c=0;c<4;c++)if(mask&1u<<c)put_win_open(ino,c,1);
 for(int k=0;k<writers;k++){wr[k].ino=ino;wr[k].ci=k;wr[k].stop=0;wr[k].opened=0;if(churn)put_win_open(ino,k,2); /* so one is open at every moment */
  pthread_create(&wr[k].th,NULL,writer,(void*)(intptr_t)k);}
 pthread_create(&closer,NULL,close_first,NULL);}
static void busy_stop(int writers){__atomic_store_n(&busy_done,1,__ATOMIC_RELEASE);pthread_join(closer,NULL);after_look=0;for(int k=0;k<writers;k++){__atomic_store_n(&wr[k].stop,1,__ATOMIC_RELEASE);pthread_join(wr[k].th,NULL);}}
static int failures;
static void file(void){ino++;srv.size=cli.size=4*CS;srv.epoch=cli.epoch=0;
 for(int c=0;c<4;c++){srv.gen[c]=10+c;map[c].have=1;map[c].view=0;map[c].gen=10+c;memset(&ent[c],0,sizeof(ent[c]));not_landed[c]=0;}
 fresh=1;gone=gap=lose=lose_moves=churn=collide=0;apart=fetches=snap_rc=cancel_after=rounds_seen=0;deadline_at=0;pulls=0;efs_client_epoch_note(ino,0);memset(buf,0xee,sizeof(buf));got=999;}
static void holds(uint32_t c,uint8_t byte){ent[c].have=ent[c].unpub=1;ent[c].byte=byte;}
static int ro(uint64_t off,size_t n){return efs_client_read_open(ino,off,n,(char*)buf,&got);}
#define WAITED(x) (__atomic_load_n(&first_closed,__ATOMIC_ACQUIRE)&&(x))
#define CASE(name, cond) do { uint64_t t0=now_ms(); int rc_=0; cond; uint64_t took=now_ms()-t0; \
 printf("K473 %s: %s (rc=%d, %llu ms)\n", name, ok&&took<2000?"PASS":"FAIL", rc_, (unsigned long long)took); \
 failures+=!(ok&&took<2000); } while (0)
int main(void){
 pthread_mutex_init(&g_client.idx_mu,NULL);int ok;
 /* within one chunk, whole and partial: the cache holds the bytes, later windows do not matter */
 file();holds(0,0x22);busy_start(ino,1,1);CASE("cache hit, whole chunk",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,0x22)));busy_stop(1);
 file();holds(0,0x22);busy_start(ino,1,1);CASE("cache hit, part of a chunk",(rc_=ro(8,16),ok=!rc_&&got==16&&all(0,16,0x22)));busy_stop(1);
 /* a miss (spans): wait for the window open now, then the map */
 file();holds(0,0x22);ent[0].spans=1;after_look=1;busy_start(ino,1,1);CASE("miss waits for the entry's windows only",(rc_=ro(0,CS),ok=late>0&&WAITED(!rc_&&got==CS&&all(0,CS,10))));busy_stop(1);
 /* across chunks: one held, one not */
 file();holds(0,0x22);after_look=1;busy_start(ino,3,2);CASE("across chunks",(rc_=ro(0,2*CS),ok=late>0&&WAITED(!rc_&&got==2*CS&&all(0,CS,0x22)&&all(CS,2*CS,11))));busy_stop(2);
 /* not yet published: no row; the written bytes, never zeros */
 file();map[0].have=0;srv.gen[0]=0;holds(0,0x33);busy_start(ino,1,1);CASE("unpublished chunk returns written bytes",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,0x33)));busy_stop(1);
 /* past the published size: the size the read sees is this client's (row or overlay), the bytes are in the entry */
 file();cli.size=3*CS;srv.size=CS;map[2].have=0;srv.gen[2]=0;holds(2,0x44);busy_start(ino,4,0);CASE("a whole chunk past the published size, PUT in flight",(rc_=ro(2*CS,CS),ok=!rc_&&got==CS&&all(0,CS,0x44)));busy_stop(0);
 file();cli.size=2*CS;srv.size=CS;map[1].have=0;srv.gen[1]=0;holds(1,0x44);busy_start(ino,2,0);CASE("from below the published size past it",(rc_=ro(CS/2,CS),ok=!rc_&&got==CS&&all(0,CS/2,10)&&all(CS/2,CS,0x44)));busy_stop(0);
 file();gone=1;CASE("NOT_FOUND after a window that opened and closed since the look",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,10)));
 /* a fetch that never succeeds beside windows that keep turning over: the error, not a loop */
 file();lose=1000000;churn=1;busy_start(ino,1,1);CASE("a fetch that always fails beside a writer ends",(rc_=ro(0,CS),ok=rc_!=0&&!got));busy_stop(1);
 /* the map names the object before its PUT landed: the fetch waits for that window */
 file();gap=1;CASE("NOT_FOUND in a gap opened after the look",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,10)));if(!gap)pthread_join(lander,NULL);
 /* two lost fetches in turn: new rounds, not a count of four; with spans too */
 file();lose=6;lose_moves=1;CASE("lost fetches under a moving map",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,16)));
 file();holds(0,0x22);ent[0].spans=1;lose=6;lose_moves=1;CASE("lost fetches, spans",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,16)));
 file();lose=100;CASE("a fetch lost with nothing moving fails",(rc_=ro(0,CS),ok=rc_!=0&&!got));
 /* K668: under the exclusive right the mappings may be kept ones naming fragments the servers moved: asked once more */
 file();efs_client_read_right=1;kept_view=1;lose=1;CASE("from the kept view a failed fetch is asked again",(rc_=ro(0,CS),ok=!rc_&&got==CS&&all(0,CS,10)));
 file();efs_client_read_right=1;lose=100;CASE("from the kept view, once",(rc_=ro(0,CS),ok=rc_!=0&&!got&&fetches==2));
 file();efs_client_read_right=1;kept_view=0;lose=1;CASE("a round that asked is not repeated",(rc_=ro(0,CS),ok=rc_!=0&&!got&&fetches==1));
 file();efs_client_read_right=1;kept_view=1;lose=1;spend=100000;deadline_at=stepped+50000;CASE("a failure after the deadline is not repeated",(rc_=ro(0,CS),ok=rc_!=0&&!got&&fetches==1));spend=0;
 efs_client_read_right=0;kept_view=0;
 /* a missing object while another chunk of its 1/256 bucket is being written: the 8 s bound (1 s a fetch here), same error */
 file();lose=1000000;collide=1;CASE("a missing object beside writes of its bucket ends after 8 s",(rc_=ro(0,CS),ok=rc_==EFS_ERR_NOT_FOUND&&!got&&fetches>=7&&fetches<=12));
 /* two chunks, each lost once, 9 s apart: the second is not judged by the first one's clock */
 file();apart=3;CASE("a second chunk's loss starts its own 8 s",(rc_=ro(0,2*CS),ok=!rc_&&got==2*CS&&all(0,CS,10)&&all(CS,2*CS,11)));
 /* a metadata group that answers BUSY: the read ends at once, as on the base; only a changing map is read again */
 file();snap_rc=EFS_ERR_BUSY;CASE("pulls BUSY end the read",(rc_=ro(0,2*CS),ok=rc_!=0&&!got&&fetches==1));
 file();snap_rc=EFS_MAP_CHANGING;cancel_after=20;CASE("a map that changes under every snapshot is read again, until cancelled",(rc_=ro(0,2*CS),ok=rc_!=0&&!got&&fetches==20));
 /* cancelled while every round finds a new map: back within one round */
 file();lose=1000000;lose_moves=1;cancel_after=30;CASE("a cancelled read ends within a round",(rc_=ro(0,CS),ok=rc_!=0&&!got&&fetches==30));
 /* a round starts only before the thread's deadline (client_read_run): each round here costs 1 s of the stepped clock */
 file();lose=1000000;lose_moves=1;deadline_at=stepped+20000;CASE("a read that keeps losing ends at the thread's deadline",(rc_=ro(0,CS),ok=rc_==EFS_ERR_IO&&!got&&fetches>1&&fetches<=20));
 /* another mount wrote: the map is pulled before the cache is asked, so the held old image is not served */
 file();ent[0].have=1;ent[0].byte=10;ent[0].gen=10;srv.gen[0]=50;fresh=0;map[0].have=0;CASE("another mount's write is not hidden",(rc_=ro(0,CS),ok=!rc_&&all(0,CS,50)));
 /* a PUT that never ends: the read fails at its bound, no zeros and no stale bytes */
 file();put_win_open(ino,0,1);deadline=now_ms()+100;CASE("a window that never closes fails the read",(rc_=ro(0,CS),ok=rc_!=0&&!got));deadline=0;put_win_close(ino,0);
 /* zero-copy: never waits and never fails beside a window; the copy path takes over */
 struct efs_read_ref refs[2];
 file();busy_start(ino,1,1);CASE("zero-copy declines beside a window",(rc_=efs_client_read_refs(ino,0,CS,refs,2),ok=rc_==0));busy_stop(1);
 return failures?1:0;
}
'''

ops = (root / 'src/client/ops.c').read_text()
snap = r'''
#include "client_internal.h"
#include <assert.h>
#include <string.h>
static int pull_rc, restamp;
int efs_client_map_fresh(efs_ino_t i, uint32_t a, uint32_t b) { (void)i; (void)a; (void)b; return 0; }
static int map_snap_keys(efs_ino_t i, uint32_t a, uint32_t b, int any, uint64_t *k) { (void)i; (void)any; memset(k, 0, (b - a) * sizeof(*k)); return 0; }
struct pull_absent;
static int pull_chunks_range(efs_ino_t i, uint32_t a, uint32_t b, struct pull_absent *ab) { (void)i; (void)a; (void)b; (void)ab; return pull_rc; }
static int map_snap_restamp(efs_ino_t i, uint32_t a, uint32_t b, const uint64_t *k) { (void)i; (void)a; (void)b; (void)k; return restamp; }
''' + ops[ops.index('#define MAP_SNAPSHOT_TRIES'):ops.index('int efs_client_map_snapshot_same(')] + r'''
int main(void) {
    uint64_t keys[EFS_PUB_UNIT_MAX];
    assert(efs_client_map_snapshot(1, 0, 2, keys) == EFS_MAP_CHANGING);
    pull_rc = EFS_ERR_BUSY;
    assert(efs_client_map_snapshot(1, 0, 2, keys) == EFS_ERR_BUSY);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k473s-') as d:
    tmp = Path(d)
    (tmp / 't.c').write_text(snap)
    inc = ['-I' + str(root / p) for p in ('include', 'src/common', 'src/client', 'deps/blake3')]
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Werror'] + inc + [str(tmp / 't.c'), '-o', str(tmp / 't')], check=True)
    subprocess.run(wrap() + [str(tmp / 't')], check=True, timeout=60)

# One dcache entry with the real look, probe, overlay and wait: a failed PUT, a second flusher, then three threads.
write = (root / 'src/client/write.c').read_text()
entry = r'''
#include "efs/dirty_ranges.h"
#include "client_internal.h"
#include "efs/write_extent.h"
#include "put_window.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#define CS 4096u
struct writer { struct { struct efs_dirty_ranges bytes; } ranges; };
struct dcache_ent { struct writer *writer; efs_ino_t ino; uint32_t ci; uint8_t *data; uint32_t len; int have_base, dirty, pin_held, stalled;
    uint64_t *own; uint8_t cut, taken_back; uint32_t snapshots, wend;
    uint64_t base_gen, body_gen, body_base, object_gen, object_seq, committed_object, committed_seq, snap_seq; };
static int efs_writer_state_owned(const struct writer *w) { return w != NULL; }
static uint8_t body[CS]; static uint64_t own[CS / 64]; static struct dcache_ent ent; static pthread_mutex_t slot = PTHREAD_MUTEX_INITIALIZER;
static uint32_t data_chunk_size(void) { return CS; }
static uint64_t row_gen = 5;
static uint64_t export_chunk_gen_of(efs_ino_t i, uint32_t c) { (void)i; (void)c; return row_gen; }
static int export_chunk_copy(efs_ino_t i, uint32_t c, struct efs_chunk_entry *o) { (void)i; (void)c; (void)o; return -1; }
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &slot; }
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t i, uint32_t c) { (void)s; (void)i; (void)c; return &ent; }
uint64_t efs_net_deadline_ms(void) { return 0; }
void efs_buf_pressure_progress(void) {}
int efs_client_any_lost(void) { return 0; }
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return UINT64_MAX; }
/* [0, n) is what this mount wrote */
static void owns(uint32_t n) { memset(own, 0, sizeof(own)); for (uint32_t i = 0; i < n; i++) own[i / 64] |= 1ull << (i % 64); }
''' + ''.join(fn(write, sig) for sig in ('static int dcache_run(', 'static int dcache_range_covered(', 'static int dcache_unpublished(',
        'static int dcache_image_current(', 'static int dcache_look(', 'int efs_dcache_copy(',
        'int efs_dcache_probe_mark(', 'int efs_dcache_copy_unpub(', 'int efs_dcache_overlay(')) + fn(read, 'static int read_wait_misses(') + r'''
static int stop;
/* The bytes this mount wrote: one generation per store, [0, n) of the chunk. */
static void store(uint8_t gen, uint32_t n) { pthread_mutex_lock(&slot); memset(body, gen, n); ent.dirty = 1; ent.pin_held = 1;
    owns(n); pthread_mutex_unlock(&slot); }
static void take(void) { pthread_mutex_lock(&slot); put_win_open(1, 0, 1); ent.dirty = 0; pthread_mutex_unlock(&slot); }
static void fail(void) { pthread_mutex_lock(&slot); ent.dirty = 1; pthread_mutex_unlock(&slot); put_win_close(1, 0); }
/* A read of [0, CS): the wait, the entry, else the fetched base (1s) under the entry's ranges. */
static void rd(uint8_t *out) { assert(!read_wait_misses(1, 0, CS));
    if (efs_dcache_copy(1, 0, 0, out, CS)) { memset(out, 1, CS); efs_dcache_overlay(1, 0, out, CS); } }
static void *writer_thread(void *a) { for (unsigned g = 2; !__atomic_load_n(&stop, __ATOMIC_ACQUIRE); g = g % 250 + 2) {
    store((uint8_t)g, (uint32_t)(uintptr_t)a); usleep(200); } return NULL; }
static void *put_thread(void *a) { (void)a; for (unsigned n = 0; !__atomic_load_n(&stop, __ATOMIC_ACQUIRE); n++) {
    take(); usleep(500); if (n % 7 == 6) fail(); else put_win_close(1, 0); } return NULL; }
static int overlapping;
static void *overlap_thread(void *a) { (void)a; take(); __atomic_store_n(&overlapping, 1, __ATOMIC_RELEASE); while (!__atomic_load_n(&stop, __ATOMIC_ACQUIRE)) {
    usleep(1000); take(); put_win_close(1, 0); } put_win_close(1, 0); return NULL; }
int main(void) {
    uint8_t out[CS]; ent.own = own; ent.data = body; ent.len = CS; ent.base_gen = 4;
    /* a part of the chunk is held; its PUT fails: the fetched base with those bytes over it */
    store(9, CS / 4); take(); fail(); rd(out); assert(out[0] == 9 && out[CS / 4 - 1] == 9 && out[CS / 4] == 1);
    /* another flusher takes the entry again before the second look */
    take(); memset(out, 0, CS); assert(efs_dcache_copy(1, 0, 0, out, CS)); memset(out, 1, CS);
    efs_dcache_overlay(1, 0, out, CS); assert(out[0] == 9 && out[CS / 4] == 1); put_win_close(1, 0);
    /* a whole chunk overwritten (have_base), its PUT in flight, no map row: the look serves it, copy_unpub does not */
    memset(body, 7, CS); ent.have_base = 1; ent.base_gen = EFS_CHUNK_BASE_UNCOND; ent.dirty = 0; ent.pin_held = 1;
    owns(CS); row_gen = 0; put_win_open(1, 0, 1);
    assert(efs_dcache_copy_unpub(1, 0, 0, out, CS)); assert(!efs_dcache_copy(1, 0, 0, out, CS) && out[CS - 1] == 7);
    put_win_close(1, 0); ent.have_base = 0; ent.base_gen = 4; row_gen = 5;
    /* a part of the chunk, overwritten under windows that always overlap: a wait for every open window ends BUSY, the
     * wait to the mark ends and the bytes come over the base */
    { pthread_t p; stop = 0; store(9, CS / 4); assert(!pthread_create(&p, NULL, overlap_thread, NULL));
      while (!__atomic_load_n(&overlapping, __ATOMIC_ACQUIRE)) usleep(100); /* a window is open from here on */
      assert(put_win_wait(1, 50) == EFS_ERR_BUSY);
      rd(out); assert(out[0] == 9 && out[CS / 4] == 1);
      __atomic_store_n(&stop, 1, __ATOMIC_RELEASE); pthread_join(p, NULL); }
    /* reader, writer and PUT threads on the one entry: never an error, never a torn or unwritten byte */
    for (int part = 0; part < 2; part++) {
        const uint32_t n = part ? CS / 4 : CS;
        pthread_t w, p; stop = 0; store(2, n);
        assert(!pthread_create(&w, NULL, writer_thread, (void *)(uintptr_t)n) && !pthread_create(&p, NULL, put_thread, NULL));
        for (int k = 0; k < 300; k++) { rd(out); assert(out[0] >= 2);
            for (uint32_t i = 1; i < CS; i++) assert(out[i] == (i < n ? out[0] : 1)); }
        __atomic_store_n(&stop, 1, __ATOMIC_RELEASE); pthread_join(w, NULL); pthread_join(p, NULL);
    }
    puts("K473 one entry, failed PUT and reader/writer/PUT threads: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k473e-') as d:
    tmp = Path(d)
    (tmp / 't.c').write_text(entry)
    inc = ['-I' + str(root / p) for p in ('include', 'src/common', 'src/client', 'deps/blake3')]
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wno-unused-function', '-Werror'] + inc +
                   [str(tmp / 't.c'), str(root / 'src/client/put_window.c'), str(root / 'src/client/progress.c'),
                    '-o', str(tmp / 't')], check=True)
    subprocess.run(wrap() + [str(tmp / 't')], check=True, timeout=60)

with tempfile.TemporaryDirectory(prefix='efs-k473-') as d:
    tmp = Path(d)
    (tmp / 't.c').write_text(code)
    inc = ['-I' + str(root / p) for p in ('include', 'src/common', 'src/client', 'deps/blake3')]
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wno-unused-variable', '-Wno-unused-function',
                    '-Werror'] + inc + [str(tmp / 't.c')] +
                   [str(root / 'src' / s) for s in ('client/put_window.c', 'client/progress.c', 'common/metrics.c')] +
                   ['-o', str(tmp / 't')], check=True)
    r = subprocess.run(wrap() + [str(tmp / 't')], timeout=120, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(r.stderr)
    slow = 'efs: read slow ino=' in r.stderr and 'efs: read rounds ino=' in r.stderr
    print('K473 a read over 8 s, and a new maximum of rounds, each log a line: %s' % ('PASS' if slow else 'FAIL'))
    r.returncode = r.returncode or not slow
# The errno: the real read_errno() (open.c) over the real table (namespace.c). No read() hands a program EBUSY.
ns_c = (root / 'src/client/efs_fuse/namespace.c').read_text()
with tempfile.TemporaryDirectory(prefix='efs-k473-errno-') as d:
    t = Path(d) / 'e.c'
    t.write_text('#include <assert.h>\n#include <errno.h>\n#include "efs/common.h"\n' + fn(ns_c, 'int efs_rc_to_errno(') +
                 fn((root / 'src/client/efs_fuse/open.c').read_text(), 'static int read_errno(') +
                 'int main(void){assert(efs_rc_to_errno(EFS_ERR_BUSY)==-EBUSY);assert(read_errno(EFS_ERR_BUSY)==-EIO);\n'
                 ' assert(read_errno(EFS_ERR_NET)==-EIO);assert(read_errno(EFS_ERR_NOMEM)==efs_rc_to_errno(EFS_ERR_NOMEM));return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-I', str(root / 'include'), str(t), '-o', d + '/e'], check=True)
    subprocess.run([d + '/e'], check=True)
    print('K473 errno: PASS')

# The fetch itself: the servers have no row yet and this mount's PUT is in flight. That is not a hole.
fetch = r'''
#include "efs/common.h"
#include "client_internal.h"
#include "put_window.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
struct efs_client g_client;
static __thread int t_reader_fetch;
static int land_in_pull;
uint64_t efs_net_deadline_ms(void){return 0;}
/* K485's refresh of this mount's own row: none here (len is not a chunk). */
static uint32_t data_chunk_size(void){return 4096;}
int efs_client_row_refresh(efs_ino_t i,uint32_t c,struct efs_chunk_entry*m){(void)i;(void)c;(void)m;return 0;}
static int fetch_mapping(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n,const struct efs_chunk_entry*e,int p){(void)i;(void)c;(void)b;(void)n;(void)e;(void)p;return EFS_ERR_NOT_FOUND;}
void efs_buf_pressure_progress(void){}
int efs_export_get_chunk(struct efs_export*e,efs_ino_t i,uint32_t c,struct efs_chunk_entry*o){(void)e;(void)i;(void)c;(void)o;return -1;}
int efs_client_pull_chunks_range_absent(efs_ino_t i,uint32_t a,uint32_t b,uint8_t*absent){(void)b;*absent=1;if(land_in_pull)put_win_close(i,a);return EFS_OK;}
static int fetch_published_once(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n,struct efs_chunk_entry*o,int*h){(void)i;(void)c;(void)b;(void)n;(void)o;(void)h;return EFS_ERR_NOT_FOUND;}
''' + STUB + DEADLINE + fn(read, 'int efs_client_fetch_published_chunk_obs(') + r'''
int main(void){
 uint8_t b[8];
 pthread_mutex_init(&g_client.idx_mu,NULL);
 put_win_open(1,0,1);
 t_reader_fetch=1;memset(b,7,8);int rc=efs_client_fetch_published_chunk_obs(1,0,b,8,NULL,NULL);
 int ok=rc==EFS_ERR_NOT_FOUND&&b[0]==7;
 printf("K473 a reader's absent beside an open window is not zeros: %s (rc=%d, byte %d)\n",ok?"PASS":"FAIL",rc,b[0]);
 t_reader_fetch=0;assert(!efs_client_fetch_published_chunk_obs(1,0,b,8,NULL,NULL)&&!b[0]); /* a flusher's merge base: unchanged */
 t_reader_fetch=1;land_in_pull=1;memset(b,7,8);assert(efs_client_fetch_published_chunk_obs(1,0,b,8,NULL,NULL)==EFS_ERR_NOT_FOUND&&b[0]==7); /* landed while asked */
 land_in_pull=0;
 t_reader_fetch=1;memset(b,7,8);assert(!efs_client_fetch_published_chunk_obs(1,0,b,8,NULL,NULL)&&!b[0]); /* no window: a hole */
 return !ok;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k473f-') as d:
    tmp = Path(d)
    (tmp / 't.c').write_text(fetch)
    inc = ['-I' + str(root / p) for p in ('include', 'src/common', 'src/client', 'deps/blake3')]
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wno-unused-variable', '-Werror'] + inc +
                   [str(tmp / 't.c'), str(root / 'src/client/put_window.c'), str(root / 'src/client/progress.c'),
                    '-o', str(tmp / 't')], check=True)
    r2 = subprocess.run(wrap() + [str(tmp / 't')], timeout=60)
if r.returncode or r2.returncode:
    raise SystemExit('K473 read path: FAIL (see the lines above)')
print('K473 read path: PASS')
