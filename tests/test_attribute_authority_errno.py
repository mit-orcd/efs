#!/usr/bin/env python3
"""Actual CHOWN/LINK must preserve unavailable authority rather than report absence."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse')
def function(name):
    m=re.search(r'^(?:static )?(?:int|void) '+name+r'\([^;]+?\)\n\{',s,re.M)
    return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include <efs/metadata.h>
#include <assert.h>
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t fuse_ino_t;
static int stage_pins,eviction_enabled,row_present,open_refs;
static void __attribute__((unused)) efs_client_stage_pin(efs_ino_t ino){assert(ino==42);stage_pins++;}
static void __attribute__((unused)) efs_client_stage_unpin(efs_ino_t ino){assert(ino==42 && stage_pins>0);stage_pins--;}
static void eviction_boundary(void){if(eviction_enabled){if(!stage_pins && !open_refs)row_present=0;assert(row_present);}}
static int stat_rc,mutation_rc,permission_rc,stat_calls,mutations,source_dir;
static uint64_t stat_generation=123;
static int access_stat,access_mask,fileid_opens;
static int virt_kind(fuse_ino_t n){(void)n;return 0;}
static int efs_client_stat_refresh(uint64_t ino,struct efs_inode *row){stat_calls++;row_present=1;*row=(struct efs_inode){.ino=ino,.mode=source_dir?S_IFDIR:S_IFREG,.generation=stat_generation};return stat_rc;}
static int check_chown_perm(const struct efs_inode *row,uid_t uid,gid_t gid){(void)row;(void)uid;(void)gid;return permission_rc;}
static int check_dir_wx(const struct efs_inode *row){(void)row;return permission_rc;}
static int efs_client_chown(uint64_t ino,uid_t uid,gid_t gid){(void)ino;(void)uid;(void)gid;mutations++;return mutation_rc;}
static int efs_client_link(uint64_t ino,uint64_t parent,const char *name){(void)ino;(void)parent;(void)name;mutations++;return mutation_rc;}
struct fuse_ctx {uid_t uid;gid_t gid;};
struct fuse_file_info {uint64_t fh;int flags,direct_io,keep_cache;};
static struct fuse_ctx context={1001,2001};
static const struct fuse_ctx *ll_ctx(void){return &context;}
static int virtual_access(uint64_t ino){(void)ino;return 0;}
static uint64_t virt_parent(uint64_t ino){return ino;}
static int feature_enabled(unsigned feature){(void)feature;return 0;}
static int commands_enabled(void){return 0;}
struct stats_ent {char text[1];size_t len;};
static int stats_snapshot(uint64_t ino,struct stats_ent *e){(void)ino;(void)e;return -EIO;}
static int virtual_file_open(struct fuse_file_info *fi,uint64_t ino,const char *text,size_t len){(void)fi;(void)ino;(void)text;(void)len;return -EIO;}
static int vq_lookup(uint64_t ino,uint64_t *dir,char *term,size_t size){(void)ino;(void)dir;(void)term;(void)size;return -1;}
static int command_script(const char *term){(void)term;return 0;}
static const char efs_command_source[]="fixture";
#define EFS_FIND_NAME ".find"
static int find_res_open(struct fuse_file_info *fi,uint64_t ino,uint64_t dir,const char *path,const char *term){(void)fi;(void)ino;(void)dir;(void)path;(void)term;return -EIO;}
static int check_access(const struct efs_inode *row,uid_t uid,gid_t gid,int mask){assert(row->ino==42 && uid==context.uid && gid==context.gid);access_stat=stat_calls;access_mask=mask;eviction_boundary();return permission_rc;}
static int efs_fuse_truncate_ino(uint64_t ino,off_t size,struct fuse_file_info *fi){(void)ino;(void)size;(void)fi;mutations++;return 0;}
static int file_opens,lease_opens,file_closes,lease_rc;
static int efs_file_open(struct fuse_file_info *fi,uint64_t ino){eviction_boundary();fi->fh=ino;file_opens++;return 0;}
static __thread uint64_t t_open_read_size;
static int efs_open_acquire(uint64_t ino){(void)ino;eviction_boundary();lease_opens++;if(!lease_rc)open_refs++;return lease_rc;}
static int efs_open_acquire_fileid(uint64_t ino,uint64_t generation){
 assert(ino==42 && generation && generation==stat_generation);
 assert(!stat_rc && !permission_rc && access_stat==stat_calls && access_mask==W_OK);
 fileid_opens++;return efs_open_acquire(ino);
}
static int efs_open_attach_delegation(uint64_t ino,struct fuse_file_info *fi)
{ assert(ino==42 && fi && open_refs); return EFS_OK; }
static int efs_fuse_release_ino(uint64_t ino,struct fuse_file_info *fi)
{ (void)ino; (void)fi; assert(0); return -EIO; }
static void efs_file_close(struct fuse_file_info *fi){fi->fh=0;file_closes++;}
'''+function('fuse_stat_errno')+function('efs_rc_to_errno')+function('fuse_fi_direct_io')+(function('fuse_open_access_mask') if 'int fuse_open_access_mask(' in s else '')+('static void fuse_open_eio_note(uint64_t ino,int rc){(void)ino;(void)rc;}\n'+function('open_gone_errno')+function('efs_fuse_open_ino_run') if 'static int efs_fuse_open_ino_run(' in s else '')+function('efs_fuse_open_ino')+function('efs_fuse_chown_ino')+function('efs_fuse_link_at')+r'''
int main(void){
 int cases[][2]={{EFS_ERR_IO,-EIO},{EFS_ERR_NET,-EIO},{EFS_ERR_NO_QUORUM,-EIO},{EFS_ERR_BUSY,-EBUSY},{EFS_ERR_NOT_PRIMARY,-EBUSY},{EFS_ERR_NOMEM,-ENOMEM},{EFS_ERR_ACCES,-EACCES},{EFS_ERR_NOT_FOUND,-ENOENT}};
 for(unsigned i=0;i<sizeof(cases)/sizeof(cases[0]);i++){
  struct fuse_file_info fi={.fh=999,.flags=O_RDONLY};
  stat_rc=cases[i][0];assert(efs_fuse_open_ino(42,&fi)==(cases[i][0]==EFS_ERR_NOT_FOUND?-ESTALE:cases[i][1]==-EBUSY?-EIO:cases[i][1])); /* K470: open() has no EBUSY */assert(fi.fh==999 && !file_opens && !lease_opens);assert(efs_fuse_chown_ino(42,1,2)==cases[i][1]);assert(efs_fuse_link_at(42,43,"target")==cases[i][1]);assert(!mutations);
 }
 stat_rc=0;permission_rc=-EPERM;assert(efs_fuse_chown_ino(42,1,2)==-EPERM);assert(efs_fuse_link_at(42,43,"target")==-EPERM);assert(!mutations);
 permission_rc=0;source_dir=1;assert(efs_fuse_link_at(42,43,"target")==-EPERM);assert(!mutations);source_dir=0;
 for(unsigned i=0;i<sizeof(cases)/sizeof(cases[0]);i++){
  mutation_rc=cases[i][0];assert(efs_fuse_link_at(42,43,"target")==cases[i][1]);
 }
 int mutation_cases[][2]={{EFS_ERR_QUOTA,-ENOSPC},{EFS_ERR_OVERFLOW,-EOVERFLOW},{EFS_ERR_AGAIN,-EAGAIN},{EFS_ERR_INVAL,-EINVAL},{EFS_ERR_NAMETOOLONG,-ENAMETOOLONG}};
 for(unsigned i=0;i<sizeof(mutation_cases)/sizeof(mutation_cases[0]);i++){mutation_rc=mutation_cases[i][0];assert(efs_fuse_link_at(42,43,"target")==mutation_cases[i][1]);}
 mutation_rc=EFS_ERR_EXIST;assert(efs_fuse_link_at(42,43,"target")==-EEXIST);
 mutation_rc=0;struct fuse_file_info fi={.flags=O_RDONLY};
 assert(!efs_fuse_open_ino(42,&fi));assert(fi.fh==42 && fi.direct_io && file_opens==1 && lease_opens==1);
 lease_rc=EFS_ERR_BUSY;assert(efs_fuse_open_ino(42,&fi)==-EIO);assert(!fi.fh && file_closes==1);
 assert(!efs_fuse_chown_ino(42,1,2));assert(!efs_fuse_link_at(42,43,"target"));
 /* Execute the actual OPEN body with an eviction scheduled at every unlocked
  * boundary between stat and the installed open reference. */
 eviction_enabled=1;open_refs=0;lease_rc=0;
 assert(!efs_fuse_open_ino(42,&fi));assert(row_present && open_refs==1 && !stage_pins);
 open_refs=0;lease_rc=EFS_ERR_BUSY;
 assert(efs_fuse_open_ino(42,&fi)==-EIO);assert(row_present && !open_refs && !stage_pins);
 permission_rc=-EACCES;
 assert(efs_fuse_open_ino(42,&fi)==-EACCES);assert(!stage_pins);
 /* The fresh-generation helper must preserve this fixture's authority,
  * DAC, lease-error and staged-eviction assertions, not merely link. */
 permission_rc=0;lease_rc=0;open_refs=0;
 fi=(struct fuse_file_info){.flags=O_WRONLY|O_APPEND};
 int before_fileid=fileid_opens,before_leases=lease_opens;
 assert(!efs_fuse_open_ino(42,&fi));
 assert(fi.fh==42 && fileid_opens==before_fileid+1 && lease_opens==before_leases+1);
 assert(open_refs==1 && !stage_pins);
 open_refs=0;lease_rc=EFS_ERR_BUSY;
 assert(efs_fuse_open_ino(42,&fi)==-EIO && !fi.fh && !open_refs && !stage_pins);
 assert(fileid_opens==before_fileid+2);
 before_fileid=fileid_opens;before_leases=lease_opens;lease_rc=0;
 permission_rc=-EACCES;
 assert(efs_fuse_open_ino(42,&fi)==-EACCES && !stage_pins);
 assert(fileid_opens==before_fileid && lease_opens==before_leases);
 permission_rc=0;
 for(unsigned i=0;i<sizeof(cases)/sizeof(cases[0]);i++){
  stat_rc=cases[i][0];
  assert(efs_fuse_open_ino(42,&fi)==(stat_rc==EFS_ERR_NOT_FOUND?-ESTALE:cases[i][1]==-EBUSY?-EIO:cases[i][1]));
  assert(fileid_opens==before_fileid && lease_opens==before_leases && !stage_pins);
 }
 stat_rc=0;stat_generation=0;
 assert(!efs_fuse_open_ino(42,&fi) && fileid_opens==before_fileid);
 assert(lease_opens==before_leases+1 && !stage_pins);

 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-attribute-authority-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix('')),'-lpthread'],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('OPEN/CHOWN/LINK: only actual absence ENOENT (OPEN: ESTALE, K131); unavailable authority, permissions and mutation errors and staged OPEN eviction handoff preserved PASS')
