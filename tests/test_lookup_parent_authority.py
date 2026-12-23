#!/usr/bin/env python3
"""Ordinary FUSE lookup uses one request for a directory and authorizes before any child adoption."""
from pathlib import Path
import re,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
def fn(name):
 m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
 return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <efs/metadata.h>
#include "delegation_fixture.h"
#include <assert.h>
#include <stdio.h>
#include <errno.h>
#include <sys/stat.h>
#include <string.h>
#include <pthread.h>
typedef uint64_t fuse_ino_t;
struct fuse_entry_param {uint64_t ino;};
static struct {uint64_t export_id;} g_client={1};
#define FUSE_ROOT_ID 1
#define EFS_STATS_NAME ".stats"
#define EFS_FIND_NAME ".find"
static int commands,child_directory,authorized,failure,adopted,rpc_calls,parent_stats,denied,notes,proof=1,parent_mode=S_IFDIR|0755;
static uint64_t authoritative_ino=42;
static int virt_kind(fuse_ino_t n){return n==((1ULL<<60)|42)?3:0;}
static fuse_ino_t virt_parent(fuse_ino_t n){return n;}
static fuse_ino_t vq_intern(fuse_ino_t n,const char*s,uint64_t version,size_t len){(void)s;(void)version;(void)len;return n;}
static void vq_unreserve(fuse_ino_t n){(void)n;}
static uint64_t virtual_version(const char*s,size_t len){(void)s;(void)len;return 0;}
static int virtual_access(fuse_ino_t n){(void)n;return 0;}
static int find_res_intern(fuse_ino_t n,const char*s,const char*name,fuse_ino_t*q){(void)n;(void)s;(void)name;(void)q;return EFS_ERR_NOT_FOUND;}
static int commands_enabled(void){return commands;}
static int command_script(const char*s){(void)s;return 0;}
static const char efs_command_source[]="test";
static fuse_ino_t virt_commands_ino(fuse_ino_t n){return n;}
static fuse_ino_t virt_find_ino(fuse_ino_t n){return n;}
static int dot_result;
static int lookup_fill(fuse_ino_t n,struct fuse_entry_param*e,void*p){(void)p;e->ino=n;return dot_result;}
static int efs_client_stat_local(efs_ino_t n,struct efs_inode*out){memset(out,0,sizeof(*out));out->ino=n;out->parent=1;out->mode=S_IFDIR|0755;return 0;}
static int efs_client_stat_refresh(efs_ino_t n,struct efs_inode*out){parent_stats++;return efs_client_stat_local(n,out);}
static int check_dir_x(struct efs_inode*n){authorized=n->ino==1 || !denied;return authorized?0:-EACCES;}
static int __attribute__((unused)) efs_client_rpc_lookup(uint64_t x,efs_ino_t p,const char*n,struct efs_inode*out){(void)x;(void)p;(void)n;rpc_calls++;out->ino=authoritative_ino;out->generation=5;out->mode=child_directory?S_IFDIR|0755:S_IFREG|0644;return failure;}
static int __attribute__((unused)) efs_client_rpc_lookup_parent(uint64_t x,efs_ino_t p,const char*n,struct efs_inode*out,struct efs_inode*parent){
 (void)x;(void)n;rpc_calls++;memset(parent,0,sizeof(*parent));
 if(proof==0)return EFS_ERR_PROTO;
 if(proof==3)return failure;
 parent->ino=proof==2?p+1:p;parent->mode=parent_mode;
 out->ino=authoritative_ino;out->generation=5;out->mode=child_directory?S_IFDIR|0755:S_IFREG|0644;return failure;
}
static void __attribute__((unused)) efs_client_lookup_note(const struct efs_inode*r){(void)r;assert(authorized);notes++;}
static void efs_client_adopt_lookup(struct efs_inode*a,struct efs_inode*b){(void)a;(void)b;adopted++;}
static void fill_entry_row(fuse_ino_t n,struct fuse_entry_param*e,struct efs_inode*r){(void)r;e->ino=n;}
/* K159: the retry pin is never armed here (no ESTALE'd OPEN), so the lookup never reaches it. */
#include <fcntl.h>
#include <sys/types.h>
struct fuse_file_info{int flags;uint64_t fh;};
struct fuse_ctx{pid_t pid;};
static unsigned k159_armed_n;
#define K159_TRIES 6
static void*t_req;
static struct fuse_ctx*fuse_req_ctx(void*r){static struct fuse_ctx c;(void)r;return &c;}
static int k159_is_armed(pid_t p){(void)p;return 0;}
static void k159_walked(pid_t p){(void)p;}
static int efs_fuse_open_ino(fuse_ino_t n,struct fuse_file_info*fi){(void)n;(void)fi;return 0;}
static void k159_pin_put(fuse_ino_t n,pid_t p,const struct fuse_file_info*fi){(void)n;(void)p;(void)fi;}
'''+fn('fuse_stat_errno')+fn('fuse_eio_line')+fn('fuse_create_eio_note')+fn('fuse_stat_errno_create')+fn('lookup_regular_barrier')+fn('efs_fuse_lookup_at')+r'''
int main(void){
 struct fuse_entry_param e={0};
 assert(!efs_fuse_lookup_at(7,"name",&e));
 assert(rpc_calls==2 && parent_stats==0 && !fixture_barriers);
 assert(adopted==1&&notes==1&&e.ino==42);
 child_directory=1;int before_dir=rpc_calls;
 assert(!efs_fuse_lookup_at(7,"dir",&e) && rpc_calls==before_dir+1 && !parent_stats);
 child_directory=0;
 adopted=notes=0;denied=1;failure=EFS_ERR_NOT_FOUND;
 assert(efs_fuse_lookup_at(7,"name",&e)==-EACCES&&!adopted&&!notes);
 failure=EFS_ERR_IO;assert(efs_fuse_lookup_at(7,"name",&e)==-EACCES&&!adopted&&!notes);
 denied=0;assert(efs_fuse_lookup_at(7,"name",&e)==-EIO&&!adopted&&!notes);
 failure=EFS_ERR_NOT_FOUND;assert(efs_fuse_lookup_at(7,"name",&e)==-ENOENT&&!adopted&&!notes);
 failure=0;assert(!efs_fuse_lookup_at(7,"name",&e)); /* independently fresh grant */
 adopted=notes=0;denied=1;assert(efs_fuse_lookup_at(7,"name",&e)==-EACCES&&!adopted&&!notes); /* revocation */
 denied=0;proof=0;assert(efs_fuse_lookup_at(7,"name",&e)==-EIO&&!adopted&&!notes);
 proof=3;denied=1;failure=EFS_ERR_IO;assert(efs_fuse_lookup_at(7,"name",&e)==-EIO&&!adopted&&!notes); /* no parent proof: original error */
 failure=EFS_ERR_NOT_FOUND;assert(efs_fuse_lookup_at(7,"name",&e)==-ENOENT&&!adopted&&!notes); /* explicit parent absence */
 denied=0;failure=0;proof=2;assert(efs_fuse_lookup_at(7,"name",&e)==-EIO&&!adopted&&!notes);
 proof=1;parent_mode=S_IFREG|0755;assert(efs_fuse_lookup_at(7,"name",&e)==-ENOTDIR&&!adopted&&!notes);
 parent_mode=S_IFDIR|0755;denied=1; /* root retains existing check_dir_x policy */
 notes=adopted=0;assert(!efs_fuse_lookup_at(1,"name",&e));
 commands=1;denied=0;failure=EFS_ERR_NOT_FOUND;notes=adopted=0;
 assert(!efs_fuse_lookup_at(7,".efs",&e)&&!notes&&!adopted);
 denied=1;assert(efs_fuse_lookup_at(7,".efs",&e)==-EACCES&&!notes&&!adopted);commands=0;
 int before=rpc_calls;assert(!efs_fuse_lookup_at(7,".",&e)&&rpc_calls==before);
 assert(!efs_fuse_lookup_at(7,"..",&e)&&rpc_calls==before&&parent_stats==1);
 assert(efs_fuse_lookup_at((1ULL<<60)|42,"child",&e)==-ENOENT&&rpc_calls==before);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-lookup-errno-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'tests'),'-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('FUSE LOOKUP parent authority: one directory RPC, protected regular lookup, fresh permission precedence, no premature adoption, special paths PASS')
