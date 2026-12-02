"""K204: an attribute read that ends with no member serving it returns EIO's status (NO_QUORUM), not BUSY.
stat(), fstat(), open() and ftruncate() have no EBUSY for it in POSIX. A reply the server did send keeps its own status."""
import pathlib,re,subprocess,tempfile,os
from sanitize_env import cflags,wrap
s=(pathlib.Path(__file__).resolve().parents[1]/'src/client/inode_rpc.c').read_text()
def fn(name,kind='int'):
 m=re.search(r'^(?:static )?'+kind+' '+name+r'\([^;]+?\)\n\{',s,re.M);assert m,'missing '+name
 return s[m.start():s.index('\n}',m.end())+2]
pre=r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
typedef uint64_t efs_export_id_t;
typedef uint64_t efs_ino_t;
struct efs_inode{unsigned content_epoch;};
struct efs_msg_inode_getattr{uint64_t export_id,ino;};
struct efs_msg_inode_reply{int status;struct efs_inode inode;};
#define EFS_OK 0
#define EFS_ERR_BUSY 5
#define EFS_ERR_NOT_PRIMARY 6
#define EFS_ERR_NO_QUORUM 7
#define EFS_ERR_NET 8
#define EFS_INODE_RPC_OK 0
#define EFS_MSG_INODE_GETATTR 1
#define EFS_MSG_INODE_GETATTR_REPLY 2
static int rc,status;
static int rpc_send_recv_owner(uint64_t ino,int type,void *q,unsigned n,int reply,void*out,unsigned cap){
 (void)ino;(void)type;(void)q;(void)n;(void)reply;(void)cap;
 *(struct efs_msg_inode_reply*)out=(struct efs_msg_inode_reply){status,{1}};return rc;}
static int rpc_status_to_efs(int st){return st==9?EFS_ERR_BUSY:-st;}
static void rpc_learn_leader(struct efs_msg_inode_reply*r){(void)r;}
static void efs_client_epoch_note(uint64_t i,unsigned e){(void)i;(void)e;}
static void vic_note(struct efs_inode*r){(void)r;}
'''
main=r'''
int main(void){
 struct efs_inode o;
 int (*f[2])(efs_export_id_t,efs_ino_t,struct efs_inode*)={efs_client_rpc_getattr,efs_client_rpc_getattr_permissions};
 for(int i=0;i<2;i++){
  rc=EFS_ERR_BUSY;assert(f[i](1,2,&o)==EFS_ERR_NO_QUORUM);
  rc=EFS_ERR_NOT_PRIMARY;assert(f[i](1,2,&o)==EFS_ERR_NO_QUORUM);
  rc=EFS_ERR_NET;assert(f[i](1,2,&o)==EFS_ERR_NET);
  rc=0;status=9;assert(f[i](1,2,&o)==EFS_ERR_BUSY);status=0;assert(f[i](1,2,&o)==EFS_OK);
 }
 return 0;
}
'''
def run(src):
 with tempfile.TemporaryDirectory(prefix='efs-getattr-eio-') as d:
  p=pathlib.Path(d)/'a.c';p.write_text(src)
  c=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-g','-Wall','-Wextra','-Werror',str(p),'-o',d+'/a'],capture_output=True,text=True)
  assert c.returncode==0,c.stderr
  return subprocess.run(wrap()+[d+'/a'],stderr=subprocess.DEVNULL,timeout=10).returncode
body=fn('getattr_exhausted').replace('static int','static __attribute__((unused)) int')+fn('efs_client_rpc_getattr')+fn('efs_client_rpc_getattr_permissions')
assert run(pre+body+main)==0
assert run(pre+body.replace('return getattr_exhausted(rc);','return rc;')+main)!=0
# the name lookup under stat() and open() (type 43): the same exhaustion, not a served status
root=pathlib.Path(__file__).resolve().parents[1]
lp=fn('efs_client_rpc_lookup_parent')
pre2=r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "efs/protocol.h"
#include "client_internal.h"
static int rc;
static int rpc_send_recv_owner(uint64_t ino,int type,void *q,unsigned n,int reply,void*out,unsigned cap){
 (void)ino;(void)type;(void)q;(void)n;(void)reply;(void)out;(void)cap;return rc;}
static int rpc_status_to_efs(int st){return -st;}
static void rpc_learn_leader(struct efs_msg_inode_reply*r){(void)r;}
'''
main2=r'''
int main(void){
 struct efs_inode a,b;
 rc=EFS_ERR_BUSY;assert(efs_client_rpc_lookup_parent(1,2,"x",&a,&b)==EFS_ERR_NO_QUORUM);
 rc=EFS_ERR_NOT_PRIMARY;assert(efs_client_rpc_lookup_parent(1,2,"x",&a,&b)==EFS_ERR_NO_QUORUM);
 rc=EFS_ERR_NET;assert(efs_client_rpc_lookup_parent(1,2,"x",&a,&b)==EFS_ERR_NET);
 return 0;
}
'''
b2=fn('getattr_exhausted')+lp
def run2(src):
 with tempfile.TemporaryDirectory(prefix='efs-lookup-eio-') as d:
  q=pathlib.Path(d)/'a.c';q.write_text(src)
  c=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-g','-w','-I'+str(root/'include'),'-I'+str(root/'src/client'),'-I'+str(root/'src'),str(q),'-o',d+'/a'],capture_output=True,text=True)
  assert c.returncode==0,c.stderr
  return subprocess.run(wrap()+[d+'/a'],stderr=subprocess.DEVNULL,timeout=10).returncode
assert run2(pre2+b2+main2)==0
assert run2(pre2+b2.replace('return getattr_exhausted(rc);','return rc;')+main2)!=0
print('PASS K204 attribute read: exhausted budget is NO_QUORUM (EIO), a served BUSY keeps BUSY; mutant killed')
