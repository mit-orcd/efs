"""DAC GETATTR must not consume writer epoch/victim-hint state (K38 trigger)."""
import pathlib,re,subprocess,tempfile,os
import csrc
from sanitize_env import cflags,wrap
s=csrc.module('inode_rpc') if 'inode_rpc' in csrc.MODULES else (pathlib.Path(__file__).resolve().parents[1]/'src/client/inode_rpc.c').read_text()
def fn(name):
 m=re.search(r'^int '+name+r'\([^;]+?\)\n\{',s,re.M);assert m,'missing '+name
 return s[m.start():s.index('\n}',m.end())+2]
pre=r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
typedef uint64_t efs_export_id_t;
typedef uint64_t efs_ino_t;
struct efs_inode{unsigned content_epoch,mode,uid,gid;};
struct efs_msg_inode_getattr{uint64_t export_id,ino;};
struct efs_msg_inode_reply{int status;struct efs_inode inode;int uncached;};
static int efs_client_row_uncached;
#define EFS_OK 0
#define EFS_ERR_BUSY 5
#define EFS_ERR_NOT_PRIMARY 6
#define EFS_ERR_NO_QUORUM 7
#define EFS_INODE_RPC_OK 0
#define EFS_MSG_INODE_GETATTR 1
#define EFS_MSG_INODE_GETATTR_REPLY 2
static int rc,status,epochs,victims,leaders,questions;
static int rpc_send_recv_owner(uint64_t ino,int type,void *q,unsigned n,int reply,void*out,unsigned cap){
 struct efs_msg_inode_getattr*r=q;assert(ino==42 && type==1 && reply==2 && n==sizeof(*r) && cap==sizeof(struct efs_msg_inode_reply));
 assert(r->export_id==7 && r->ino==42);questions++;
 *(struct efs_msg_inode_reply*)out=(struct efs_msg_inode_reply){status,{99,04755,100,200},0};return rc;
}
static int rpc_status_to_efs(int s){return -s;}
static void rpc_learn_leader(struct efs_msg_inode_reply*r){(void)r;leaders++;}
static void efs_client_epoch_note(uint64_t i,unsigned e){assert(i==42 && e==99);epochs++;}
static void vic_note(struct efs_inode*r){(void)r;victims++;}
'''
main=r'''
int main(void){
 struct efs_inode out={0};
 assert(!efs_client_rpc_getattr_permissions(7,42,&out));
 assert(out.mode==04755 && out.uid==100 && out.gid==200 && out.content_epoch==99);
 assert(questions==1 && leaders==1 && !epochs && !victims);
 assert(!efs_client_rpc_getattr_permissions(7,42,0));assert(!epochs && !victims);
 rc=-50;out.mode=123;assert(efs_client_rpc_getattr_permissions(7,42,&out)==-50 && out.mode==123);
 rc=0;status=9;assert(efs_client_rpc_getattr_permissions(7,42,&out)==-9 && out.mode==123);
 status=0;assert(!efs_client_rpc_getattr(7,42,&out));assert(epochs==1 && victims==1);
 return 0;
}
'''
exh=re.search(r'^static int getattr_exhausted\([^;]+?\)\n\{.*?\n\}\n',s,re.M|re.S).group(0).replace('static int','static __attribute__((unused)) int')
normal=fn('efs_client_rpc_getattr');dac=fn('efs_client_rpc_getattr_permissions')
def run(dac):
 with tempfile.TemporaryDirectory(prefix='efs-permission-question-') as d:
  p=pathlib.Path(d)/'a.c';p.write_text(pre+exh+normal+dac+main)
  c=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-g','-Wall','-Wextra','-Werror',str(p),'-o',d+'/a'],capture_output=True,text=True)
  assert c.returncode==0,c.stderr
  return subprocess.run(wrap()+[d+'/a'],stderr=subprocess.DEVNULL,timeout=10).returncode
assert run(dac)==0
for call in ['efs_client_epoch_note(ino, r.inode.content_epoch);','vic_note(&r.inode);']:
 mutant=dac.replace('    rpc_learn_leader(&r);','    rpc_learn_leader(&r);\n    '+call)
 assert mutant!=dac and run(mutant)!=0,call
print('PASS permission-only authority question: current DAC fields, failure retention, no writer epoch/victim learning; normal GETATTR unchanged; 2 mutants killed')
