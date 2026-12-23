#!/usr/bin/env python3
"""Execute production DAC callbacks; baseline and each omitted fix must fail.
Real multi-UID/exec/write coverage is tests/posix/posix_identity.py on Linux FUSE.
"""
import os, pathlib, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap
root=pathlib.Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse')
def fn(name):
    import re
    m=re.search(r'^(?:static )?int '+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,'missing '+name
    return s[m.start():s.index('\n}',m.end())+2]
pre=r'''
#include <efs/metadata.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
typedef uint64_t fuse_ino_t;
struct fuse_ctx { uid_t uid; gid_t gid; };
static struct fuse_ctx ctx={300,300};
static const struct fuse_ctx *ll_ctx(void){return &ctx;}
#define CAP_CHOWN 0
#define CAP_DAC_OVERRIDE 1
#define CAP_DAC_READ_SEARCH 2
#define CAP_FOWNER 3
#define CAP_FSETID 4
/* K450: stands for /proc; here uid 0 has every capability (tests/test_k450_capable.py runs the real one). */
static int __attribute__((unused)) caller_capable(int c,long long u,long long g){(void)c;(void)u;(void)g;return ctx.uid==0;}
static struct {int export_id;} g_client;
static struct efs_inode parent, victim, source, destination;
static int refresh_error,lookup_error,changes,group_member,adoptions;
static int fuse_stat_errno(int rc){return rc==EFS_ERR_NOT_FOUND?-ENOENT:-EIO;}
static int efs_rc_to_errno(int rc){return rc? -EIO:0;}
static int fuse_unlink_errno(int rc){return efs_rc_to_errno(rc);}
static int virt_kind(fuse_ino_t i){(void)i;return 0;}
static int check_dir_wx(const struct efs_inode *i){(void)i;return 0;}
static int caller_in_inode_group(gid_t g){(void)g;return group_member;}
const char *efs_strerror(int rc){(void)rc;return "fixture error";}
static int efs_client_stat_refresh(fuse_ino_t i,struct efs_inode *r){
 adoptions++;if(refresh_error)return refresh_error;
 *r=i==1?parent:destination;return 0;
}
static int __attribute__((unused)) efs_client_rpc_getattr_permissions(int e,fuse_ino_t i,struct efs_inode*r){
 (void)e;if(refresh_error)return refresh_error;*r=i==1?parent:destination;return 0;
}
static int efs_client_rpc_lookup(int e,fuse_ino_t i,const char *n,struct efs_inode *r){
 (void)e;(void)i;if(lookup_error)return lookup_error;
 *r=n[0]=='s'?source:victim;return 0;
}
static int efs_client_unlink(fuse_ino_t i,const char*n,int d){(void)i;(void)n;(void)d;changes++;return 0;}
static int efs_client_chmod(fuse_ino_t i,mode_t mode){(void)i;destination.mode=mode;changes++;return 0;}
static int efs_client_rename_at(fuse_ino_t a,fuse_ino_t b,const char*c,fuse_ino_t d,const char*e){
 (void)a;(void)b;(void)c;(void)d;(void)e;changes++;return 0;
}
'''
names=['check_sticky','check_sticky_name','fuse_open_access_mask','efs_fuse_unlink_at','efs_fuse_rmdir_at','efs_fuse_chmod_ino','efs_fuse_rename_at']
main=r'''
int main(void){
 parent.ino=1;parent.uid=100;parent.mode=S_IFDIR|01777;
 destination.ino=2;destination.uid=200;destination.mode=S_IFREG|0644;
 victim.uid=200;source.uid=300;
 assert(efs_fuse_unlink_at(1,"victim")==-EPERM && !changes);
 assert(efs_fuse_rmdir_at(1,"victim")==-EPERM && !changes);
 assert(efs_fuse_rename_at(1,"victim",2,"absent",0,0)==-EPERM && !changes);
 destination.mode=S_IFDIR|01777;
 assert(efs_fuse_rename_at(1,"source",2,"victim",0,0)==-EPERM && !changes);
 ctx.uid=200;assert(!efs_fuse_unlink_at(1,"victim"));
 ctx.uid=100;assert(!efs_fuse_rmdir_at(1,"victim"));
 ctx.uid=0;assert(!efs_fuse_unlink_at(1,"victim"));
 ctx.uid=300;parent.mode=0777;assert(!efs_fuse_unlink_at(1,"victim"));
 parent.mode=01777;lookup_error=EFS_ERR_NET;assert(efs_fuse_unlink_at(1,"victim")==-EIO);
 lookup_error=EFS_ERR_NOT_FOUND;assert(check_sticky_name(&parent,"absent",1)==0);
 assert(check_sticky_name(&parent,"absent",0)==-ENOENT);lookup_error=0;
 changes=0;destination.mode=S_IFREG|0644;int before_adopt=adoptions;
 assert(efs_fuse_chmod_ino(2,0777)==-EPERM && !changes);
 ctx.uid=200;group_member=1;assert(!efs_fuse_chmod_ino(2,02755));assert(destination.mode==02755);
 group_member=0;assert(!efs_fuse_chmod_ino(2,02755));assert(destination.mode==0755);
 ctx.uid=0;assert(!efs_fuse_chmod_ino(2,02755));assert(destination.mode==02755);
 refresh_error=EFS_ERR_NET;assert(efs_fuse_chmod_ino(2,0777)==-EIO);
 assert(adoptions==before_adopt);
 assert(fuse_open_access_mask(O_RDONLY)==R_OK);
 assert(fuse_open_access_mask(O_WRONLY)==W_OK);
 assert(fuse_open_access_mask(O_RDWR)==(R_OK|W_OK));
#ifdef __linux__
 assert(fuse_open_access_mask(O_RDONLY|0x20)==X_OK);
#endif
 return 0;
}
'''
body='\n'.join(fn(n) for n in names)
# Execute the actual capability-negotiation block, rather than checking text.
a=s.index('        conn->max_read =',s.index('void efs_fuse_init('));b=s.index('    efs_client_stage_set_pin_hooks',a)
init=r'''
#define FUSE_CAP_HANDLE_KILLPRIV (1u<<20)
#define FUSE_CAP_HANDLE_KILLPRIV_V2 (1u<<21)
struct connection {unsigned max_read,max_write,max_readahead,max_background,congestion_threshold,want,capable;};
static unsigned fuse_chunk_size(void){return 131072;}
static void negotiate(struct connection *conn){if(conn){
'''+s[a:b]+r'''}
static void capabilities(void){struct connection c={0};c.want=~0u;c.capable=~0u;negotiate(&c);
 assert(!(c.want & (FUSE_CAP_HANDLE_KILLPRIV|FUSE_CAP_HANDLE_KILLPRIV_V2)));}
'''
main=main.replace('int main(void){','int main(void){capabilities();')
def run(body,init):
    with tempfile.TemporaryDirectory(prefix='efs-five-permissions-') as d:
        c=pathlib.Path(d)/'test.c';c.write_text(pre+body+init+main)
        p=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-g','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(c),'-o',d+'/test'],capture_output=True,text=True)
        assert p.returncode==0,p.stderr
        return subprocess.run(wrap()+[d+'/test'],stderr=subprocess.DEVNULL,timeout=10).returncode
assert run(body,init)==0,'production callbacks failed'
mutants=[('sticky unlink',body.replace('int sticky = check_sticky_name(&parent, name, 0);','int sticky = 0;',1),init),
 ('sticky source',body.replace('rc = check_sticky(&src_parent, &src);','rc = 0;'),init),
 ('sticky replacement',body.replace('rc = check_sticky_name(&dst_parent, newname, 1);','rc = 0;'),init),
 ('chmod dirty EOF adoption',body.replace('rc = efs_client_rpc_getattr_permissions(g_client.export_id, (efs_ino_t)ino, &row);','rc = efs_client_stat_refresh((efs_ino_t)ino, &row);'),init),
 ('chmod owner',body.replace('ctx->uid != row.uid','0'),init),
 ('killpriv',body,init.replace('conn->want &= ~FUSE_CAP_HANDLE_KILLPRIV;','(void)conn;')),
 ('killpriv v2',body,init.replace('conn->want &= ~FUSE_CAP_HANDLE_KILLPRIV_V2;','(void)conn;'))]
if os.uname().sysname=='Linux':mutants.append(('exec only',body.replace('return X_OK;','return R_OK;'),init))
for name,b,i in mutants:
    assert (b,i)!=(body,init),name+' did not apply'
    assert run(b,i)!=0,name+' mutant survived'
print('PASS production sticky source/replacement/unlink/rmdir, chmod ownership/groups, exec intent, killpriv negotiation;',len(mutants),'mutants killed')
