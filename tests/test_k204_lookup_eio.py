"""K204: an unservable name read (lookup_parent exhausted: NO_QUORUM) is EIO for every caller of the lookup:
stat()/open()/mkdir() (efs_fuse_lookup_at), unlink()/rmdir() (check_sticky_name), rename() (efs_fuse_rename_at), open(O_CREAT)'s
retry (efs_fuse_create_at, which only polls and ignores the status). A status the server sent (BUSY) keeps EBUSY."""
import pathlib,re,subprocess,tempfile,os
from sanitize_env import cflags,wrap
R=pathlib.Path(__file__).resolve().parents[1]
rd=lambda p:(R/'src/client/efs_fuse'/p).read_text()
def fn(src,name):
 m=re.search(r'^int '+name+r'\([^;]+?\)\n\{',src,re.M);assert m,'missing '+name
 return src[m.start():src.index('\n}\n',m.end())+3]
sup=rd('support.c')
h=r'''#include <assert.h>
#include <errno.h>
#define EFS_OK 0
#define EFS_ERR_ACCES 1
#define EFS_ERR_BUSY 5
#define EFS_ERR_NOT_PRIMARY 6
#define EFS_ERR_NO_QUORUM 7
#define EFS_ERR_NOT_FOUND 2
#define EFS_ERR_NOMEM 3
#define EFS_ERR_EXIST 4
#define EFS_ERR_NAMETOOLONG 9
#define EFS_ERR_QUOTA 10
'''+fn(sup,'fuse_stat_errno')+r'''
int main(void){assert(fuse_stat_errno(EFS_ERR_NO_QUORUM)==-EIO);assert(fuse_stat_errno(EFS_ERR_BUSY)==-EBUSY);return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-lookup-eio-') as d:
 p=pathlib.Path(d)/'a.c';p.write_text(h)
 c=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-w',str(p),'-o',d+'/a'],capture_output=True,text=True);assert c.returncode==0,c.stderr
 assert subprocess.run(wrap()+[d+'/a'],timeout=10).returncode==0
# each caller hands the lookup status to fuse_stat_errno(_create) untouched: no BUSY remap between the call and the return
def after(src,call,ret):
 i=src.index(call);j=src.index(ret,i);seg=src[i:j]
 assert 'BUSY' not in seg and 'NOT_PRIMARY' not in seg,call
after(rd('support.c'),'efs_client_rpc_lookup(g_client.export_id, dir->ino, name, &victim)','return fuse_stat_errno(rc)')       # unlink, rmdir
after(rd('release.c'),'efs_client_rpc_lookup(g_client.export_id, (efs_ino_t)parent, name, &src)','return fuse_stat_errno(rc)')  # rename
after(rd('lookup.c'),'efs_client_rpc_lookup_parent(g_client.export_id,(efs_ino_t)parent,name,&row,&prow)','fuse_stat_errno_create(lookup_rc==EFS_OK')  # mkdir, stat, open
after(rd('lookup.c'),'rc = lookup_rc;','return fuse_stat_errno_create(rc, "lookup"')
print('PASS K204 lookup: NO_QUORUM is EIO for lookup, unlink, rmdir, rename and the create retry; BUSY from the server stays EBUSY')
