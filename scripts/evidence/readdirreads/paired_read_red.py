#!/usr/bin/env python3
"""Evidence for readdirreads (dropped): readdir() of a directory whose entries are spread over both raft groups waits for one quorum read, not two.

server_raft_host_readdir, cut from raft_host.c with host_get_dir_row, host_read_inode_lanes_reuse and
host_read_inode_lanes_mask, is compiled against stubs that count, for one READDIR RPC (one page of a getdents64()):
  - blocking quorum-read waits: one per host_read_index (one group), one per host_read_index_pair (two groups at once),
  - the groups each wait fenced. The unfenced row (efs_meta_apply_get_inode) is the hint; the fenced row
    (efs_meta_apply_get_inode_tx) is what the reply must follow; a case can make them differ.

Named checks:
  W1  one blocking quorum-read wait per RPC, whatever the layout: LOCAL, HASHED with lanes only in the parent's group,
      HASHED or SPLITTING spread over both groups, and a later page of the spread directory (non-zero cookie).
  F1  (K121) the transactional row read and the KV scan run only after every group they touch was fenced by a
      quorum read of this RPC; a second RPC fences again (nothing is reused across RPCs).
  F2  a refusal of either group fails the RPC: NOT_PRIMARY, no names, no scan, at most 3 waits.
  U1  a lane group this member does not host: forwarded after one wait to a member hosting {pg, lg} (count 2),
      as on devel.
  H1  a wrong hint (it names fewer or more lane groups than the fenced row): served from the fenced row, every group
      of the fenced row read before the scan, at most 3 waits.
  H2  the hinted group refuses but the fenced row does not need it: served, as on devel.

Mutants of the fix, each killed by the named check: scalar-first-read (W1), covered-overwritten (W1), mask-dropped
(the helper's proof mask discarded: W1), refusal-ignored (the helper's error dropped: F2). Devel's source fails W1
(2 waits in the spread cases)."""
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

# Evidence only (readdirreads, dropped Dec 4): not wired into make test. Run it against a source tree:
#   python3 scripts/evidence/readdirreads/paired_read_red.py [TREE]
# TREE defaults to this checkout. Red on devel (W1: 2 waits); green on a tree with readdir-paired-read-fix.patch
# (or with EFS_RAFT_HOST_SOURCE naming a patched raft_host.c).
here = Path(__file__).resolve().parents[3]
root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else here
sys.path.insert(0, str(here / 'tests'))
os.environ.setdefault('EFS_RAFT_HOST_SOURCE', str(root / 'src/server/raft_host.c'))
import csrc  # noqa: E402


def cut(s, head, end='\n}\n'):
    a = s.index(head)
    return s[a:s.index(end, a) + len(end)]


def program(s):
    ctx = cut(s, 'struct host_txn_read_context {', '\n};\n')
    fns = ['static int host_get_dir_row(', 'static int host_read_inode_lanes_reuse(',
           'static int host_read_inode_lanes_mask(', 'void server_raft_host_readdir(']
    return HEAD + ctx + '\n'.join(cut(s, f) for f in fns) + MAIN


HEAD = r'''
#include "efs/common.h"
#include "efs/raft.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
struct host_view {int has,leader;};
struct efs_raft_host {struct efs_kv *kv;int gv;};
static struct efs_raft_host g_h;
static struct efs_raft_host *g_host=&g_h;
/* the case */
static efs_ino_t P_INO;static uint8_t LAYOUT;static uint64_t USED,HINT_USED;static int hosted[3];static int refuse[3];
/* counters of one RPC */
static unsigned waits,scans,fwds,row_tx_reads,fwd_nn,f1_bad;static uint8_t fenced,fwd_need;
static inline int host_accepting(const struct efs_raft_host *h){(void)h;return 1;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;return hosted[g];}
static void host_view_get(int *gv,uint8_t g,struct host_view *v){(void)gv;(void)g;v->has=1;v->leader=0;}
static void host_need_both(uint8_t *need){need[0]=EFS_RAFT_GROUP_SHARD;need[1]=EFS_RAFT_GROUP_SHARD2;}
static int host_hint_peer(struct efs_raft_host *h,const uint8_t *g,int ng){(void)h;(void)g;(void)ng;return 0;}
static uint8_t rc_to_inode_status(int rc){return rc==EFS_OK?EFS_INODE_RPC_OK:rc==EFS_ERR_NOT_PRIMARY?EFS_INODE_RPC_NOT_PRIMARY:EFS_INODE_RPC_ERROR;}
static void host_fwd_readdir(struct efs_raft_host *h,efs_ino_t parent,uint32_t max_ents,uint32_t after_src,
 const char *after_name,struct efs_msg_inode_readdir_reply *out,const uint8_t *groups,int ng){
 (void)h;(void)parent;(void)max_ents;(void)after_src;(void)after_name;fwds++;fwd_nn=(unsigned)ng;fwd_need=0;
 for(int i=0;i<ng;i++)fwd_need|=(uint8_t)(1u<<groups[i]);
 out->status=EFS_INODE_RPC_NOT_PRIMARY;}
/* one blocking wait: a quorum read of one group */
static int host_read_index(struct efs_raft_host *h,uint8_t g,int *hint){
 (void)h;if(hint)*hint=-1;waits++;if(refuse[g]||!hosted[g])return EFS_ERR_NOT_PRIMARY;fenced|=(uint8_t)(1u<<g);return EFS_OK;}
/* one blocking wait: the quorum reads of two groups asked at once */
static int host_read_index_pair(struct efs_raft_host *h,uint8_t a,uint8_t b,int *hint){
 (void)h;if(hint)*hint=-1;waits++;if(refuse[a]||refuse[b]||!hosted[a]||!hosted[b])return EFS_ERR_NOT_PRIMARY;
 fenced|=(uint8_t)((1u<<a)|(1u<<b));return EFS_OK;}
static int host_txn_read_coord(void *user,const struct efs_txid *t,uint32_t shard,int *decision){
 (void)user;(void)t;(void)shard;(void)decision;abort();}
static int host_txn_coord(void *user,const struct efs_txid *t,uint32_t shard,int *decision){
 (void)user;(void)t;(void)shard;(void)decision;abort();}
/* lane i lives in shard i: odd lanes in group 0 (the parent's), even lanes in group 2 */
uint32_t efs_kv_lane_shard(efs_ino_t ino,uint8_t lane){(void)ino;return lane;}
static void fill_row_bits(struct efs_meta_row *row,uint64_t used){
 memset(row,0,sizeof(*row));row->ino=P_INO;row->mode=S_IFDIR|0755;row->nlink=2;row->layout=LAYOUT;row->generation=1;
 row->used_shards=LAYOUT==EFS_META_LAYOUT_LOCAL?0:used;}
static void fill_row(struct efs_meta_row *row){fill_row_bits(row,USED);}
static uint8_t need_mask(void){
 uint8_t n=(uint8_t)(1u<<efs_raft_shard_group(efs_kv_inode_shard(P_INO)));
 if(LAYOUT!=EFS_META_LAYOUT_LOCAL)
  for(unsigned i=0;i<EFS_META_LANES;i++)if(USED&(1ull<<i))n|=(uint8_t)(1u<<efs_raft_shard_group(i));
 return n;}
/* an unfenced hint read: allowed before any fence (host_read_inode_lanes_mask plans its pair from it) */
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out){
 (void)kv;assert(ino==P_INO);fill_row_bits(out,HINT_USED);return EFS_OK;}
/* F1: the row that decides the reply is read only after its group was fenced in this RPC */
int efs_meta_apply_get_inode_tx(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn coord,void *ctx,struct efs_meta_row *out){
 (void)kv;(void)coord;(void)ctx;assert(ino==P_INO);
 if(!(fenced&(1u<<efs_raft_shard_group(efs_kv_inode_shard(ino)))))f1_bad++;row_tx_reads++;fill_row(out);return EFS_OK;}
/* F1: the scan runs only after every group it touches was fenced in this RPC */
int efs_meta_apply_readdir_tx_bounded(struct efs_kv *kv,efs_ino_t dir,struct efs_meta_dir_cursor *cur,
 struct efs_meta_dir_ent *out,uint32_t max,uint32_t *n,uint32_t *remaining,efs_txn_coord_fn coord,void *ctx){
 (void)kv;(void)out;(void)max;(void)coord;(void)ctx;assert(dir==P_INO);
 if((fenced&need_mask())!=need_mask())f1_bad++;scans++;*n=0;*remaining-=6;cur->done=1;return EFS_OK;}
'''

MAIN = r'''
static int bad;
static void reset(void){waits=scans=fwds=row_tx_reads=fwd_nn=f1_bad=0;fenced=fwd_need=0;}
static struct efs_msg_inode_readdir_reply rep;
static void check(int ok,const char *name,const char *label){if(!ok){printf("%s FAIL %s: waits=%u status=%u scans=%u fwds=%u\n",name,label,waits,rep.status,scans,fwds);bad=1;}}
static void call(uint32_t after_src,const char *after_name){
 reset();server_raft_host_readdir(P_INO,256,after_src,after_name,&rep);
 if(f1_bad){printf("F1 FAIL: a row or the scan read before its group was fenced in this RPC\n");bad=1;}}
static void setup(uint8_t layout,uint64_t used,uint64_t hint_used){
 LAYOUT=layout;USED=used;HINT_USED=hint_used;hosted[0]=hosted[2]=1;refuse[0]=refuse[2]=0;}
#define PARENT_ONLY ((1ull<<1)|(1ull<<3))
#define SPREAD ((1ull<<1)|(1ull<<2)|(1ull<<5))
int main(void){
 struct {const char *label;uint8_t layout;uint64_t used;uint32_t after_src;const char *after_name;} cs[]={
  {"local",EFS_META_LAYOUT_LOCAL,0,0,""},
  {"hashed-parent-group-only",EFS_META_LAYOUT_HASHED,PARENT_ONLY,0,""},
  {"hashed-spread",EFS_META_LAYOUT_HASHED,SPREAD,0,""},
  {"splitting-spread",EFS_META_LAYOUT_SPLITTING,(1ull<<1)|(1ull<<2),0,""},
  {"hashed-spread-later-page",EFS_META_LAYOUT_HASHED,SPREAD,9,"n0512"},
 };
 P_INO=(7ull<<EFS_KV_SHARD_BITS)|1u; /* shard 1: group 0 */
 for(unsigned i=0;i<sizeof(cs)/sizeof(cs[0]);i++){
  setup(cs[i].layout,cs[i].used,cs[i].used);
  call(cs[i].after_src,cs[i].after_name);
  printf("%s: status=%u waits=%u fenced=0x%x scans=%u fwds=%u\n",cs[i].label,rep.status,waits,fenced,scans,fwds);
  assert(rep.status==EFS_INODE_RPC_OK && scans==1 && !fwds && row_tx_reads>=1);
  check(waits==1,"W1",cs[i].label);
  /* F1: the next RPC fences again */
  call(cs[i].after_src,cs[i].after_name);
  assert(rep.status==EFS_INODE_RPC_OK && waits>=1 && scans==1);
  /* F2: a refusal of either group's read (the pair refused, then the scalar fallback) fails the RPC: NOT_PRIMARY,
   * no names, no scan, at most 3 waits */
  for(int g=0;g<=2;g+=2){
   if(!(need_mask()&(1u<<g)))continue;
   refuse[0]=refuse[2]=0;refuse[g]=1;call(cs[i].after_src,cs[i].after_name);
   check(rep.status==EFS_INODE_RPC_NOT_PRIMARY && !scans && rep.count==0 && waits<=3,"F2",cs[i].label);
  }
 }
 /* U1: a lane group this member does not host: devel forwards from the lane loop after one wait, need {pg, lg} */
 setup(EFS_META_LAYOUT_HASHED,SPREAD,SPREAD);hosted[2]=0;call(0,"");
 printf("unhosted-lane-group: status=%u waits=%u fwds=%u need=0x%x nn=%u\n",rep.status,waits,fwds,fwd_need,fwd_nn);
 check(waits==1 && fwds==1 && fwd_nn==2 && fwd_need==0x5 && !scans,"U1","unhosted-lane-group");
 /* H1: the hint names only the parent's group, the fenced row a spread: the other group is read before the scan
  * (the scan stub asserts every group of the fenced row is fenced) */
 setup(EFS_META_LAYOUT_HASHED,SPREAD,PARENT_ONLY);call(0,"");
 printf("wrong-hint-misses: status=%u waits=%u fenced=0x%x scans=%u\n",rep.status,waits,fenced,scans);
 check(rep.status==EFS_INODE_RPC_OK && scans==1 && fenced==0x5 && waits<=3,"H1","wrong-hint-misses");
 /* H1: the hint names a spread, the fenced row only the parent's group: served from the fenced row */
 setup(EFS_META_LAYOUT_HASHED,PARENT_ONLY,SPREAD);call(0,"");
 printf("wrong-hint-extra: status=%u waits=%u fenced=0x%x scans=%u\n",rep.status,waits,fenced,scans);
 check(rep.status==EFS_INODE_RPC_OK && scans==1 && waits<=3,"H1","wrong-hint-extra");
 /* H2: the hinted group refuses but the fenced row does not need it: the parent's group alone serves, as on devel */
 setup(EFS_META_LAYOUT_HASHED,PARENT_ONLY,SPREAD);refuse[2]=1;call(0,"");
 printf("wrong-hint-refused-unneeded: status=%u waits=%u scans=%u\n",rep.status,waits,scans);
 check(rep.status==EFS_INODE_RPC_OK && scans==1 && waits<=3,"H2","wrong-hint-refused-unneeded");
 if(bad)return 1;
 puts("readdir: one quorum-read wait per RPC, every group fenced before the scan, refusal never scans PASS");
 return 0;
}
'''


def mutants(s):
    """Each mutant of the fix and the check that must kill it."""
    a = s.index('void server_raft_host_readdir(')
    b = s.index('\n}\n', a)
    f = s[a:b]
    for name, check, old, new in (
            ('scalar-first-read', 'W1', 'rc = host_read_inode_lanes_mask(h, parent, &hint, &covered);',
             'rc = host_read_index(h, efs_raft_shard_group(efs_kv_inode_shard(parent)), &hint);'),
            ('covered-overwritten', 'W1', 'covered |= (uint8_t)(1u << efs_raft_shard_group(efs_kv_inode_shard(parent)));',
             'covered = (uint8_t)(1u << efs_raft_shard_group(efs_kv_inode_shard(parent)));'),
            ('mask-dropped', 'W1', 'rc = host_read_inode_lanes_mask(h, parent, &hint, &covered);',
             '{ uint8_t lost = 0; rc = host_read_inode_lanes_mask(h, parent, &hint, &lost); }'),
            ('refusal-ignored', 'F2', 'rc = host_read_inode_lanes_mask(h, parent, &hint, &covered);',
             '(void)host_read_inode_lanes_mask(h, parent, &hint, &covered); rc = EFS_OK;')):
        if old in f:
            yield name, check, s[:a] + f.replace(old, new, 1) + s[b:]


def compile_run(src, d, name):
    c = Path(d) / (name + '.c')
    c.write_text(src)
    exe = Path(d) / name
    cc = shlex.split(os.environ.get('CC', 'cc'))
    r = subprocess.run(cc + ['-std=gnu11', '-w', '-I' + str(root / 'include'), '-I' + str(root / 'src/server'),
                             str(c), '-o', str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, (name, r.stderr[-3000:])
    return subprocess.run([str(exe)], capture_output=True, text=True)


def main():
    s = csrc.module('raft_host')
    with tempfile.TemporaryDirectory(prefix='efs-readdir-paired-read-') as d:
        r = compile_run(program(s), d, 'readdir')
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr[-2000:])
        if r.returncode != 0:
            print('readdir paired read: FAIL (rc=%d)' % r.returncode)
            return 1
        names = []
        for name, check, text in mutants(s):
            m = compile_run(program(text), d, name)
            killed = m.returncode != 0 and (check + ' FAIL') in m.stdout
            print('mutant %s %s by %s' % (name, 'killed' if killed else 'SURVIVED', check))
            if not killed:
                sys.stdout.write(m.stdout[-1500:])
                return 1
            names.append(name)
        if names != ['scalar-first-read', 'covered-overwritten', 'mask-dropped', 'refusal-ignored']:
            print('readdir paired read: FAIL (mutants not all made: %s)' % names)
            return 1
    print('readdir paired read: PASS')
    return 0


sys.exit(main())
