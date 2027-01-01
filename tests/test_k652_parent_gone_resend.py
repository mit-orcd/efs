#!/usr/bin/env python3
"""K652: unlink(), link(), rename(), rmdir(), symlink() and mknod() sent again after they were applied answer ENOENT when another process
removed the parent directory (or, for link(), the source inode) in between.

Each of the three functions is cut out of src/server/raft_host.c from its start through the block that looks for the
request's receipt; the rest of the body is replaced by the answer for the rc reached there (NOT_FOUND is ENOENT).
Stubs: the parent (or source) row read answers NOT_FOUND when that row is gone; the receipt is found on the shard
where the first copy wrote it (the dentry shard of the name: the parent's inode shard for layout LOCAL, the name's
lane shard otherwise). With the parent still there the resend finds the receipt; with it gone the receipt is not
looked for.
"""
import os, subprocess, sys, tempfile
import csrc

s = csrc.module('raft_host')

def body(sig, end_marker):
    a = s.index(sig)
    b = s.index(end_marker, a)
    b = s.index('\n    }\n', b) + len('\n    }\n')
    return s[a:b] + '    set_inode_rc(out, rc, hint);\n}\n'

create = body('static void host_create_ex(efs_ino_t parent,', 'host_opid_reply_ino(h, parent, name, &rep, 0, out);')
rmdir = body('void server_raft_host_rmdir(efs_ino_t parent, const char *name,\n                            const struct', 'host_rmdir_reply(parent, name, &rep, hint, out);')
unlink = body('static void host_unlink_impl(efs_ino_t parent, const char *name, int is_dir,', 'host_remove_reply(h, parent, name, &rep, hint, out);')
link = body('void server_raft_host_link(efs_ino_t src_ino, efs_ino_t new_parent,', 'host_opid_reply_ino(h, new_parent, new_name, &rep, 0, out);')
rename = body('void server_raft_host_rename_at(efs_ino_t old_parent, const char *old_name,', 'host_opid_reply_ino(h, new_parent, new_name, &rep, 0, out);')

head = r'''
#include <stdint.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <string.h>
#include <stdio.h>
#define EFS_OK 0
#define EFS_ERR_NOT_FOUND -2
#define EFS_ERR_NOT_PRIMARY -15
#define EFS_ERR_INVAL -22
#define EFS_ERR_STALE -16
#define EFS_ERR_UNREGISTERED -99
#define EFS_FAULTS 0
#define HOST_CMD_MAX 8
#define EFS_KV_KEY_MAX 8
#define EFS_META_DENT_BYTES 8
#define EFS_EXPIRY_KEY_BYTES 8
#define EFS_EXPIRY_RECORD_BYTES 8
#define EFS_META_REAP_VAL 8
#define EFS_META_LANES 4
#define EFS_META_LAYOUT_LOCAL 0
#define EFS_META_LAYOUT_SPLITTING 1
#define EFS_META_LAYOUT_HASHED 2
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_GROUP_SHARD2 1
#define S_IFMT 0170000
#define S_IFDIR 0040000
typedef uint64_t efs_ino_t;
struct efs_raft_host { void *kv; };
static struct efs_raft_host gh; static struct efs_raft_host *g_host=&gh;
struct efs_opid_req { int x; uint64_t ack; struct { uint64_t seq; uint32_t session_epoch; } id; };
struct efs_victim { int x; };
struct efs_meta_row { int mode; uint8_t layout; uint64_t active_lanes; };
struct efs_meta_dentry { int type; uint64_t ino; };
struct efs_meta_stat { int x; };
struct efs_opid_reply { int rc; };
struct efs_msg_inode_reply { int status; };
struct efs_txid { int x; };
struct efs_txn_parts { int x; };
struct efs_txn_ino_delta { int x; };
struct efs_expiry_change { int x; };
struct host_pver_guard { int x; };
struct efs_meta_dentry_drop { int x; };
struct host_ug { int x; };
enum { EFS_INODE_RPC_OK=0, EFS_INODE_RPC_ERROR=1, EFS_INODE_RPC_INVAL=2 };
static int g_victim_moved;
/* model: parent directories are LOCAL (0) or HASHED (2); receipt of the applied request sits on the dentry shard */
static int layout, parent_gone, source_gone, new_parent_gone, receipt_hits;
#define INODE_SHARD(p) ((uint32_t)(100 + (p)))
#define LANE_SHARD(p, n) ((uint32_t)(200 + (p) * 10 + (unsigned char)(n)[0] % 7))
static uint32_t receipt_shard_parent; static const char *receipt_shard_name;
#define S_ISDIR(m) ((m)==1)
static int host_accepting(struct efs_raft_host *h){(void)h;return 1;}
#define EFS_TXN_NAMESPACE_MAX_PART 4
#define EFS_META_INO_BYTES 8
struct efs_meta_dir_cursor { int x; };
struct efs_meta_dir_ent { int x; };
struct host_idx_ref { int x; };
static void host_rmdir_reply(efs_ino_t p,const char*n,const struct efs_opid_reply*r,int hint,struct efs_msg_inode_reply*o){(void)p;(void)n;(void)hint;o->status=r->rc;}
static int host_namespace_session_admit_covered(struct efs_raft_host*h,uint32_t s,const struct efs_opid_req*q,int*hint,uint8_t c){(void)h;(void)s;(void)q;(void)hint;(void)c;return 0;}
static int host_namespace_leader_hint(struct efs_raft_host*h,int g){(void)h;(void)g;return -1;}
static uint32_t efs_kv_inode_shard(efs_ino_t i){return INODE_SHARD(i);}
static uint8_t efs_kv_dir_lane(const char *n){return (uint8_t)((unsigned char)n[0] % 7);}
static uint32_t efs_kv_lane_shard(efs_ino_t p,uint8_t l){return (uint32_t)(200 + p * 10 + l);}
static uint32_t efs_kv_dentry_shard(efs_ino_t p,const char*n,uint8_t layout_){return layout_==0?INODE_SHARD(p):LANE_SHARD(p,n);}
static int efs_raft_shard_group(uint32_t s){(void)s;return 0;}
static int host_hosts(struct efs_raft_host*h,int g){(void)h;(void)g;return 1;}
static int host_hosts_all(struct efs_raft_host*h,const uint8_t*g,int n){(void)h;(void)g;(void)n;return 1;}
static int host_read_index(struct efs_raft_host*h,int g,int*hint){(void)h;(void)g;(void)hint;return 0;}
static uint64_t now_ns(void){return 1;}
#define host_fwd_unlink(...) ((void)0)
#define host_fwd_link(...) ((void)0)
#define host_fwd_rename(...) ((void)0)
static void host_need_both(uint8_t*n){(void)n;}
static void bounce_add(uint8_t*g,int*n,int m,int x){(void)g;(void)m;(void)x;(*n)++;}
static int efs_meta_apply_get_inode(void*kv,efs_ino_t i,struct efs_meta_row*r){(void)kv;r->mode=1;r->layout=(uint8_t)layout;
  if (i == 1) return parent_gone ? EFS_ERR_NOT_FOUND : EFS_OK;
  if (i == 2) return new_parent_gone ? EFS_ERR_NOT_FOUND : EFS_OK;
  return EFS_OK;}
static int host_get_dir_row(struct efs_raft_host*h,efs_ino_t i,void*x,struct efs_meta_row*r){(void)x;
  if (i == 7) { r->mode=2; r->layout=0; r->active_lanes=0; return source_gone ? EFS_ERR_NOT_FOUND : EFS_OK; }
  return efs_meta_apply_get_inode(h->kv,i,r);}
static int host_namespace_session_admit_after_group(struct efs_raft_host*h,uint32_t s,const struct efs_opid_req*q,int o,int g,int*hint){(void)h;(void)s;(void)q;(void)o;(void)g;(void)hint;return 0;}
static int host_namespace_session_admit(struct efs_raft_host*h,uint32_t s,const struct efs_opid_req*q,int*hint){(void)h;(void)s;(void)q;(void)hint;return 0;}
static int host_opid_replay(struct efs_raft_host*h,uint32_t sh,const struct efs_opid_req*q,struct efs_opid_reply*r){
  (void)h;(void)q;receipt_hits++;
  if (sh == efs_kv_dentry_shard(receipt_shard_parent, receipt_shard_name, (uint8_t)layout)) { r->rc=0; return 1; }
  return 0;}
static int host_remove_replay(struct efs_raft_host*h,uint32_t shard,efs_ino_t parent,const struct efs_opid_req*q,struct efs_opid_reply*rep){
  uint32_t old = efs_kv_inode_shard(parent);
  int hit = host_opid_replay(h, shard, q, rep);
  if (!hit && old != shard) { hit = host_opid_replay(h, old, q, rep); if (hit == EFS_ERR_UNREGISTERED) hit = 0; }
  return hit;}
static void host_remove_reply(struct efs_raft_host*h,efs_ino_t p,const char*n,const struct efs_opid_reply*r,int hint,struct efs_msg_inode_reply*o){(void)h;(void)p;(void)n;(void)hint;o->status=r->rc;}
static void host_opid_reply_ino(struct efs_raft_host*h,efs_ino_t p,const char*n,const struct efs_opid_reply*r,uint8_t cv,struct efs_msg_inode_reply*o){(void)h;(void)p;(void)n;(void)cv;o->status=r->rc;}
static void set_inode_rc(struct efs_msg_inode_reply*o,int rc,int hint){(void)hint;o->status=rc;}
static void host_ug_free(struct host_ug*u){(void)u;}
/* what host_create_ex() needs up to its receipt look */
#define efs_kv_lsm_ino_revision(k,i) 0
#define EFS_META_SYMLINK_MAX 8
#define EFS_CREATE_F_HOLD 1
#define EFS_CREATE_F_PENDING 2
#define EFS_CREATE_F_SYMLINK 4
#define S_IFREG 0100000
#define S_IFLNK 0120000
#define S_IFIFO 0010000
#define S_ISLNK(m) (((m)&S_IFMT)==S_IFLNK)
#define S_ISREG(m) (((m)&S_IFMT)==S_IFREG)
struct efs_meta_attrs { uint32_t uid, gid; uint64_t now; };
struct host_txn_read_context { struct efs_raft_host *host; uint8_t covered; };
static int efs_opid_req_valid(const struct efs_opid_req*q){return q->id.seq!=0;}
static int host_expiry_births(struct efs_raft_host*h){(void)h;return 0;}
static int host_expiry_on(struct efs_raft_host*h){(void)h;return 0;}
static int pack_create_cmd(uint8_t*c,uint32_t*l,efs_ino_t p,uint32_t m,const char*n,const struct efs_meta_attrs*a,uint64_t o,int x,int y,const struct efs_opid_req*q,int pend){(void)c;(void)p;(void)m;(void)n;(void)a;(void)o;(void)x;(void)y;(void)q;(void)pend;*l=1;return 0;}
static void host_txn_read_coord(void){}
static int efs_meta_apply_get_inode_tx(void*kv,efs_ino_t i,void(*cb)(void),void*t,struct efs_meta_row*r){(void)cb;(void)t;return efs_meta_apply_get_inode(kv,i,r);}
#define server_raft_host_mkdir(...) ((void)0)
#define host_fwd_create(...) ((void)0)
'''

main = r'''
static int fails;
static void check(const char *call, const char *what, int want_ok, int status){
  int ok = want_ok ? status == 0 : status == EFS_ERR_NOT_FOUND;
  printf("K652 %s resend, %s: status=%d receipt probes=%d (want %s)%s\n", call, what, status, receipt_hits,
         want_ok ? "0" : "ENOENT", ok ? "" : "  <-- FAIL");
  if (!ok) fails++;
}
int main(void){
  struct efs_msg_inode_reply out; struct efs_opid_req q={0};
  for (layout = 0; layout <= 2; layout += 2) {
    const char *lay = layout ? "hashed parent" : "local parent";
    char what[80];
    /* unlink of "f" in parent 1 */
    receipt_shard_parent=1; receipt_shard_name="f";
    parent_gone=0; receipt_hits=0; host_unlink_impl(1,"f",0,&q,NULL,&out);
    snprintf(what,sizeof what,"parent still there, %s",lay); check("unlink",what,1,out.status);
    parent_gone=1; receipt_hits=0; host_unlink_impl(1,"f",0,&q,NULL,&out);
    snprintf(what,sizeof what,"parent removed, %s",lay); check("unlink",what,1,out.status);
    /* link of source 7 as "g" in parent 1 */
    receipt_shard_parent=1; receipt_shard_name="g";
    parent_gone=0; source_gone=0; receipt_hits=0; server_raft_host_link(7,1,"g",&q,&out);
    snprintf(what,sizeof what,"parent and source still there, %s",lay); check("link",what,1,out.status);
    parent_gone=1; source_gone=0; receipt_hits=0; server_raft_host_link(7,1,"g",&q,&out);
    snprintf(what,sizeof what,"parent removed, %s",lay); check("link",what,1,out.status);
    parent_gone=0; source_gone=1; receipt_hits=0; server_raft_host_link(7,1,"g",&q,&out);
    snprintf(what,sizeof what,"source inode gone, %s",lay); check("link",what,1,out.status);
    /* rename "a" in parent 1 to "b" in parent 2 */
    receipt_shard_parent=2; receipt_shard_name="b";
    parent_gone=0; new_parent_gone=0; source_gone=0; receipt_hits=0; server_raft_host_rename_at(1,"a",2,"b",&q,NULL,&out);
    snprintf(what,sizeof what,"both parents still there, %s",lay); check("rename",what,1,out.status);
    parent_gone=1; receipt_hits=0; server_raft_host_rename_at(1,"a",2,"b",&q,NULL,&out);
    snprintf(what,sizeof what,"old parent removed, %s",lay); check("rename",what,1,out.status);
    parent_gone=0; new_parent_gone=1; receipt_hits=0; server_raft_host_rename_at(1,"a",2,"b",&q,NULL,&out);
    snprintf(what,sizeof what,"new parent removed, %s",lay); check("rename",what,1,out.status);
    new_parent_gone=0;
    /* rmdir of "d" in parent 1 */
    receipt_shard_parent=1; receipt_shard_name="d";
    parent_gone=0; receipt_hits=0; server_raft_host_rmdir(1,"d",&q,NULL,&out);
    snprintf(what,sizeof what,"parent still there, %s",lay); check("rmdir",what,1,out.status);
    parent_gone=1; receipt_hits=0; server_raft_host_rmdir(1,"d",&q,NULL,&out);
    snprintf(what,sizeof what,"parent removed, %s",lay); check("rmdir",what,1,out.status);
    parent_gone=0;
    /* symlink() and mknod() of "s" in parent 1 (the plain CREATE) */
    receipt_shard_parent=1; receipt_shard_name="s";
    struct efs_opid_req cq={0,1,{5,1}};
    for (int fifo = 0; fifo < 2; fifo++) {
      const char *call = fifo ? "mknod" : "symlink";
      uint32_t mode = fifo ? (S_IFIFO|0644) : (S_IFLNK|0777);
      uint32_t fl = fifo ? 0 : EFS_CREATE_F_SYMLINK;
      for (parent_gone = 0; parent_gone < 2; parent_gone++) {
        receipt_hits=0; host_create_ex(1,"s",mode,0,0,fl,0,&cq,0,0,0,&out,NULL,0,fifo?NULL:(const uint8_t*)"t",fifo?0:1);
        snprintf(what,sizeof what,"parent %s, %s",parent_gone?"removed":"still there",lay); check(call,what,1,out.status);
      }
      parent_gone=0;
    }
  }
  printf(fails ? "K652 RED: %d cases\n" : "K652 PASS\n", fails);
  return fails != 0;
}
'''

helper = ''
if 'static int host_k652_receipt_gone(' in s:  # the repair: cut it in too
    a = s.index('static int host_k652_receipt_gone(')
    helper = s[a:s.index('\n}\n', a) + 3]

src = head + helper + create + rmdir + unlink + link + rename + main
with tempfile.TemporaryDirectory() as d:
    c = os.path.join(d, 't.c')
    open(c, 'w').write(src)
    r = subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wno-unused-function', '-Wno-unused-variable',
                        '-o', os.path.join(d, 't'), c], capture_output=True, text=True)
    if r.returncode:
        print(r.stderr)
        sys.exit(2)
    r = subprocess.run([os.path.join(d, 't')], capture_output=True, text=True)
    print(r.stdout, end='')
    sys.exit(r.returncode)
