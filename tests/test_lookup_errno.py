#!/usr/bin/env python3
"""Actual FUSE LOOKUP callback must not report unavailable authority as absence."""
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
static int failure,adopted,stale_local,rpc_calls;
static uint64_t authoritative_ino=42;
static int virt_kind(fuse_ino_t n){return n==((1ULL<<60)|42)?3:0;}
static fuse_ino_t virt_parent(fuse_ino_t n){return n;}
static fuse_ino_t vq_intern(fuse_ino_t n,const char*s,uint64_t version,size_t len){(void)s;(void)version;(void)len;return n;}
static void vq_unreserve(fuse_ino_t n){(void)n;}
static uint64_t virtual_version(const char*s,size_t len){(void)s;(void)len;return 0;}
static int virtual_access(fuse_ino_t n){(void)n;return 0;}
static int find_res_intern(fuse_ino_t n,const char*s,const char*name,fuse_ino_t*q){(void)n;(void)s;(void)name;(void)q;return EFS_ERR_NOT_FOUND;}
static int commands_enabled(void){return 0;}
static int command_script(const char*s){(void)s;return 0;}
static const char efs_command_source[]="test";
static fuse_ino_t virt_commands_ino(fuse_ino_t n){return n;}
static fuse_ino_t virt_find_ino(fuse_ino_t n){return n;}
static int dot_result;
static int lookup_fill(fuse_ino_t n,struct fuse_entry_param*e,void*p){(void)p;e->ino=n;return dot_result;}
static int efs_client_stat_local(efs_ino_t n,struct efs_inode*out){memset(out,0,sizeof(*out));out->ino=n;out->parent=1;out->mode=S_IFDIR|0755;return 0;}
static int efs_client_stat_refresh(efs_ino_t n,struct efs_inode*out){return efs_client_stat_local(n,out);}
static int check_dir_x(struct efs_inode*n){(void)n;return 0;}
static int efs_client_rpc_lookup_parent(uint64_t x,efs_ino_t p,const char*n,struct efs_inode*out,struct efs_inode*parent){(void)x;(void)n;rpc_calls++;efs_client_stat_local(p,parent);out->ino=authoritative_ino;out->generation=7;out->mode=S_IFREG|0644;return failure;}
static void efs_client_lookup_note(const struct efs_inode*r){(void)r;}
static void efs_client_adopt_lookup(struct efs_inode*a,struct efs_inode*b){(void)a;(void)b;adopted++;}
static void fill_entry_row(fuse_ino_t n,struct fuse_entry_param*e,struct efs_inode*r){(void)r;e->ino=n;}
/* K159: the retry pin is never armed here (no ESTALE'd OPEN), so the lookup never reaches it. */
#include <fcntl.h>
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
 int cases[][2]={{EFS_ERR_IO,-EIO},{EFS_ERR_NET,-EIO},{EFS_ERR_NO_QUORUM,-EIO},{EFS_ERR_BUSY,-EIO},{EFS_ERR_NOT_PRIMARY,-EIO},{EFS_ERR_NOMEM,-ENOMEM},{EFS_ERR_ACCES,-EACCES},{EFS_ERR_NOT_FOUND,-ENOENT}};
 for(unsigned i=0;i<sizeof(cases)/sizeof(cases[0]);i++){failure=cases[i][0];assert(efs_fuse_lookup_at(1,"name",&e)==cases[i][1]);assert(!adopted);}
 failure=0;assert(!efs_fuse_lookup_at(1,"name",&e)&&adopted==1&&e.ino==42);
 stale_local=1;adopted=0;failure=EFS_ERR_NOT_FOUND;
 int before=rpc_calls;assert(efs_fuse_lookup_at(1,"old-directory",&e)==-ENOENT);assert(rpc_calls==before+1&&!adopted);
 failure=EFS_ERR_NET;assert(efs_fuse_lookup_at(1,"old-directory",&e)==-EIO&&!adopted);
 failure=0;authoritative_ino=84;assert(!efs_fuse_lookup_at(1,"old-directory",&e)&&e.ino==84&&adopted==1);
 fuse_ino_t virtual_file=(1ULL<<60)|42;
 /* D42: no NFS re-export, so no LOOKUP(virtual file, ".") handle
  * reconstruction: "." under a virtual file is ENOENT like any child. */
 assert(efs_fuse_lookup_at(virtual_file,"child",&e)==-ENOENT);
 dot_result=0;assert(efs_fuse_lookup_at(virtual_file,".",&e)==-ENOENT);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-lookup-errno-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'tests'),'-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('FUSE LOOKUP: IO/network/quorum errors stay IO, an exhausted lookup (BUSY, NOT_PRIMARY) is EIO (K204), memory/access preserved, only actual absence ENOENT PASS')
