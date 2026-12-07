#!/usr/bin/env python3
"""K210: link(), unlink(), rename(), mkdir() and rmdir() re-probe the request's receipt when their name check disagrees.

A copy of a request that the mount sent again can commit between the receipt probe and the name check; the check then
reads the first copy's own effect. Each name-check block is cut out of src/server/raft_host.c and run with stubs that
model that order: the probe misses, the first copy commits during the lookup, the next probe hits.
Mutant selector: EFS_K210_MUTANT=link|unlink|rename|mkdir|rmdir drops that block's re-probe (the case must then fail);
rmdir_old|rename_old put the probe outside the lookup's guard, as before (the missing-parent case must then fail).
"""
import os, subprocess, sys, tempfile
import csrc

s = csrc.module('raft_host')
mutant = os.environ.get('EFS_K210_MUTANT', '')


def cut(fn, start, end, guard=False):
    f = s.index(fn)
    a = s.index(start, f)
    if guard:  # the block includes the 'if (rc == EFS_OK)' that guards the lookup
        a = s.rindex('if (rc == EFS_OK)', 0, a)
    b = s.index(end, a)
    return s[a:b + len(end)]


blocks = {
    'link': cut('void server_raft_host_link(',
                'if (rc == EFS_OK) {\n        rc = efs_meta_apply_lookup_tx(h->kv, new_parent, new_name',
                'if (rc == EFS_ERR_NOT_FOUND)\n            rc = EFS_OK;\n    }'),
    'unlink': cut('static void host_unlink_impl(',
                  'rc = efs_meta_apply_lookup_tx(h->kv, parent, name, host_txn_coord, h, &dent);',
                  'rc = EFS_ERR_ISDIR;'),
    'rename': cut('void server_raft_host_rename_at(',
                  'rc = efs_meta_apply_lookup_tx(h->kv, old_parent, old_name',
                  'is_dir = 1;', True),
    'mkdir': cut('void server_raft_host_mkdir(', 'stage = 5;',
                 '        return;\n    }\n'),
    'rmdir': cut('void server_raft_host_rmdir(',
                 'rc = efs_meta_apply_lookup_tx(h->kv, parent, name, host_txn_coord, h, &dent);',
                 'rc = EFS_ERR_INVAL;', True),
}
helper = ''
if 'static int host_receipt_after_name_check(' in s:
    a = s.index('static int host_receipt_after_name_check(')
    helper = s[a:s.index('\n}\n', a) + 3]

def old_placement(blk):
    # the probe outside the guard: it also runs when the lookup did not (a missing parent)
    p = blk.index('if (rc == EFS_OK) {')
    i = p + len('if (rc == EFS_OK) {')
    depth, j = 1, i
    while depth:
        depth += {'{': 1, '}': -1}.get(blk[j], 0)
        j += 1
    inner = blk[i:j - 1]
    k = inner.index(';') + 1
    return blk[:p] + 'if (rc == EFS_OK)' + inner[:k] + inner[k:] + blk[j:]


if mutant.endswith('_old'):
    blocks[mutant[:-4]] = old_placement(blocks[mutant[:-4]])
elif mutant:  # remove that block's re-probe: the call becomes one that never finds a receipt
    blocks[mutant] = blocks[mutant].replace('host_receipt_after_name_check(', 'host_receipt_dropped(')
for k in blocks:  # the block answers with a bare return; the harness reads that as -1000
    blocks[k] = blocks[k].replace('return;', 'return -1000;')

src = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#define EFS_OK 0
#define EFS_ERR_EXIST -17
#define EFS_ERR_NOT_FOUND -2
#define EFS_ERR_ISDIR -21
#define EFS_ERR_INVAL -22
#define EFS_ROOT_INO 99
#define S_IFMT 0170000
#define S_IFDIR 0040000
typedef uint64_t efs_ino_t;
struct efs_raft_host {void *kv;};
struct efs_opid_req {int x;};
struct efs_opid_reply {int rc;};
struct efs_meta_dentry {uint32_t type;uint64_t ino;};
struct efs_msg_inode_reply {int status;};
static int stage, admission_deferred, txn;
#define host_txn_read_coord host_txn_coord
static int committed, receipt_present, lookup_ok_when_committed, parent_missing, lookups;
static void set_inode_rc(struct efs_msg_inode_reply *o,int rc,int hint){(void)hint;o->status=rc;}
static int host_txn_coord(void){return 0;}
static int efs_meta_apply_lookup_tx(void *kv,efs_ino_t p,const char *n,void *c,void *h,struct efs_meta_dentry *d){
 (void)kv;(void)p;(void)n;(void)c;(void)h;
 lookups++;committed=1; /* the first copy commits while the lookup runs, after the receipt probe missed */
 d->type=0;d->ino=1;
 return lookup_ok_when_committed?EFS_OK:EFS_ERR_NOT_FOUND;
}
static int host_opid_replay(struct efs_raft_host *h,uint32_t sh,const struct efs_opid_req *q,struct efs_opid_reply *r){
 (void)h;(void)sh;(void)q;if(parent_missing)return -99;/* UNREGISTERED: dsh never admitted */if(committed&&receipt_present){r->rc=0;return 1;}return 0;}
static int host_remove_replay(struct efs_raft_host *h,uint32_t sh,efs_ino_t p,const struct efs_opid_req *q,struct efs_opid_reply *r){
 (void)p;return host_opid_replay(h,sh,q,r);}
static void host_opid_reply_ino(struct efs_raft_host *h,efs_ino_t p,const char *n,const struct efs_opid_reply *r,uint8_t cv,struct efs_msg_inode_reply *o){
 (void)h;(void)p;(void)n;(void)cv;o->status=r->rc;}
static void host_rmdir_reply(efs_ino_t p,const char *n,const struct efs_opid_reply *r,int hint,struct efs_msg_inode_reply *o){
 (void)p;(void)n;(void)hint;o->status=r->rc;}
static void host_remove_reply(struct efs_raft_host *h,efs_ino_t p,const char *n,const struct efs_opid_reply *r,int hint,struct efs_msg_inode_reply *o){
 (void)h;(void)p;(void)n;(void)hint;o->status=r->rc;}
static int host_receipt_dropped(struct efs_raft_host *h,uint32_t sh,efs_ino_t p,const char *n,const struct efs_opid_req *q,int rm,int hint,struct efs_msg_inode_reply *o){
 (void)h;(void)sh;(void)p;(void)n;(void)q;(void)rm;(void)hint;(void)o;return 0;}
''' + helper + r'''
static int run_link(struct efs_msg_inode_reply *out){
 struct efs_raft_host hh,*h=&hh;struct efs_opid_req qq,*q=&qq;struct efs_meta_dentry dent;
 efs_ino_t new_parent=1;const char *new_name="g";uint32_t dsh=1;int hint=-1,rc=EFS_OK;
 ''' + blocks['link'] + r'''
 (void)dent;(void)dsh;(void)hint;(void)q;(void)h;(void)new_parent;(void)new_name;
 return rc;
}
static int run_unlink(struct efs_msg_inode_reply *out){
 struct efs_raft_host hh,*h=&hh;struct efs_opid_req qq,*q=&qq;struct efs_meta_dentry dent;
 efs_ino_t parent=1;const char *name="g";uint32_t dsh=1;int hint=-1,rc=EFS_OK;
 if(rc==EFS_OK){
 ''' + blocks['unlink'] + r'''
 }
 (void)dent;(void)dsh;(void)hint;(void)q;(void)h;(void)parent;(void)name;
 return rc;
}
static int run_rename(struct efs_msg_inode_reply *out,int rc0){
 struct efs_raft_host hh,*h=&hh;struct efs_opid_req qq,*q=&qq;struct efs_meta_dentry dent;
 efs_ino_t new_parent=2,old_parent=1;const char *new_name="g",*old_name="f";uint32_t dsh=1;int hint=-1,rc=rc0,is_dir=0;
 ''' + blocks['rename'] + r'''
 (void)dent;(void)dsh;(void)hint;(void)q;(void)h;(void)old_parent;(void)new_parent;(void)old_name;(void)new_name;(void)is_dir;
 return rc;
}
static int run_mkdir(struct efs_msg_inode_reply *out){
 struct efs_raft_host hh,*h=&hh;struct efs_opid_req qq,*q=&qq;struct efs_meta_dentry dent;
 efs_ino_t parent=1;const char *name="d";uint32_t dsh=1;int hint=-1,rc=EFS_OK;
 if(rc==EFS_OK){
 ''' + blocks['mkdir'] + r'''
 (void)dent;(void)dsh;(void)hint;(void)q;(void)h;(void)parent;(void)name;
 return rc;
}
static int run_rmdir(struct efs_msg_inode_reply *out,int rc0){
 struct efs_raft_host hh,*h=&hh;struct efs_opid_req qq,*q=&qq;struct efs_meta_dentry dent;
 efs_ino_t parent=1;const char *name="d";uint32_t dsh=1;int hint=-1,rc=rc0;
 ''' + blocks['rmdir'] + r'''
 (void)dent;(void)dsh;(void)hint;(void)q;(void)h;(void)parent;(void)name;
 return rc;
}
static int fails;
#define CHECK(c,msg) do{if(!(c)){printf("FAIL %s\n",msg);fails++;}}while(0)
int main(void){
 struct efs_msg_inode_reply o;
 int rc;
 /* race: the probe misses, the first copy commits during the lookup, its receipt answers the next probe */
 committed=0;receipt_present=1;lookup_ok_when_committed=1;memset(&o,-7,sizeof o);
 rc=run_link(&o);CHECK(rc==-1000&&o.status==0,"link: the first copy's own name answers its receipt (0), not EEXIST");
 committed=0;receipt_present=1;lookup_ok_when_committed=0;memset(&o,-7,sizeof o);
 rc=run_unlink(&o);CHECK(rc==-1000&&o.status==0,"unlink: the first copy's own removal answers its receipt (0), not ENOENT");
 committed=0;receipt_present=1;lookup_ok_when_committed=0;memset(&o,-7,sizeof o);
 rc=run_rename(&o,EFS_OK);CHECK(rc==-1000&&o.status==0,"rename: the first copy's own move answers its receipt (0), not ENOENT");
 committed=0;receipt_present=1;lookup_ok_when_committed=1;memset(&o,-7,sizeof o);
 rc=run_mkdir(&o);CHECK(rc==-1000&&o.status==0,"mkdir: the first copy's own directory answers its receipt (0), not EEXIST");
 committed=0;receipt_present=1;lookup_ok_when_committed=0;memset(&o,-7,sizeof o);
 rc=run_rmdir(&o,EFS_OK);CHECK(rc==-1000&&o.status==0,"rmdir: the first copy's own removal answers its receipt (0), not ENOENT");
 /* controls: no receipt (another client holds or removed the name): the check's verdict stands */
 committed=0;receipt_present=0;lookup_ok_when_committed=1;memset(&o,-7,sizeof o);
 rc=run_link(&o);CHECK(o.status==EFS_ERR_EXIST,"link control: a foreign name is still EEXIST");
 committed=0;receipt_present=0;lookup_ok_when_committed=0;memset(&o,-7,sizeof o);
 rc=run_unlink(&o);CHECK(rc==EFS_ERR_NOT_FOUND,"unlink control: a foreign removal is still ENOENT");
 committed=0;receipt_present=0;lookup_ok_when_committed=0;memset(&o,-7,sizeof o);
 rc=run_rename(&o,EFS_OK);CHECK(rc==EFS_ERR_NOT_FOUND,"rename control: a foreign removal is still ENOENT");
 committed=0;receipt_present=0;lookup_ok_when_committed=1;memset(&o,-7,sizeof o);
 rc=run_mkdir(&o);CHECK(o.status==EFS_ERR_EXIST,"mkdir control: a foreign name is still EEXIST");
 committed=0;receipt_present=0;lookup_ok_when_committed=0;memset(&o,-7,sizeof o);
 rc=run_rmdir(&o,EFS_OK);CHECK(rc==EFS_ERR_NOT_FOUND,"rmdir control: a foreign removal is still ENOENT");
 /* the parent is already missing (another client removed it): the lookup never ran, ENOENT stays */
 parent_missing=1;committed=0;receipt_present=1;lookups=0;memset(&o,-7,sizeof o);
 rc=run_rmdir(&o,EFS_ERR_NOT_FOUND);CHECK(rc==EFS_ERR_NOT_FOUND&&!lookups,"rmdir: a missing parent stays ENOENT, no receipt probe");
 memset(&o,-7,sizeof o);
 rc=run_rename(&o,EFS_ERR_NOT_FOUND);CHECK(rc==EFS_ERR_NOT_FOUND&&!lookups,"rename: a missing parent stays ENOENT, no receipt probe");
 parent_missing=0;
 if(!fails)puts("K210 receipt after name check: link, unlink, rename, mkdir, rmdir PASS");
 return fails!=0;
}
'''
with tempfile.TemporaryDirectory() as d:
    c = os.path.join(d, 't.c')
    open(c, 'w').write(src)
    r = subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wno-unused-function',
                        '-o', os.path.join(d, 't'), c], capture_output=True, text=True)
    if r.returncode:
        print(r.stderr)
        sys.exit(2)
    r = subprocess.run([os.path.join(d, 't')], capture_output=True, text=True)
    print(r.stdout, end='')
    sys.exit(r.returncode)
