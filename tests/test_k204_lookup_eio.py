"""K204: the FUSE lookup op (stat(), open(), and the name walk before mkdir) maps an exhausted lookup (BUSY / NOT_PRIMARY from
the retry loop) to NO_QUORUM, which is EIO. The lookups of unlink(), rmdir() and rename() keep BUSY: POSIX lists EBUSY for them and
K126 ruled "the victim kept moving: EBUSY". The second half (those callers keep BUSY) also passes on devel: a guard,
not a red-before. The control for K204 is the mutant in test_k204_getattr_eio.py; the first half fails on devel."""
import pathlib,re,subprocess,tempfile,os
from sanitize_env import cflags,wrap
R=pathlib.Path(__file__).resolve().parents[1]
rd=lambda p:(R/'src/client'/p).read_text()
ir=rd('inode_rpc.c');ops=rd('ops.c');lk=rd('efs_fuse/lookup.c');sup=rd('efs_fuse/support.c')
def fn(src,name,kind='int'):
 m=re.search(r'^(?:static )?'+kind+' '+name+r'\([^;]+?\)\n\{',src,re.M);assert m,'missing '+name
 return src[m.start():src.index('\n}',m.end())+2]
# 1. the FUSE status mapping and the mapping line in the lookup op
h=r'''#include <assert.h>
#include <errno.h>
#define EFS_OK 0
#define EFS_ERR_ACCES 1
#define EFS_ERR_NOT_FOUND 2
#define EFS_ERR_NOMEM 3
#define EFS_ERR_EXIST 4
#define EFS_ERR_BUSY 5
#define EFS_ERR_NOT_PRIMARY 6
#define EFS_ERR_NO_QUORUM 7
#define EFS_ERR_NAMETOOLONG 9
#define EFS_ERR_QUOTA 10
'''+fn(sup,'fuse_stat_errno')+r'''
int main(void){assert(fuse_stat_errno(EFS_ERR_NO_QUORUM)==-EIO);assert(fuse_stat_errno(EFS_ERR_BUSY)==-EBUSY);return 0;}
'''
def build(src,extra=()):
 d=tempfile.mkdtemp(prefix='efs-lookup-eio-');p=pathlib.Path(d)/'a.c';p.write_text(src)
 c=subprocess.run([os.environ.get('CC','cc')]+cflags()+['-O1','-w']+list(extra)+[str(p),'-o',d+'/a'],capture_output=True,text=True);assert c.returncode==0,c.stderr
 return subprocess.run(wrap()+[d+'/a'],timeout=10,stderr=subprocess.DEVNULL).returncode
assert build(h)==0
i=lk.index('efs_client_rpc_lookup_parent(g_client.export_id,(efs_ino_t)parent,name,&row,&prow)')
assert 'lookup_rc=EFS_ERR_NO_QUORUM' in lk[i:lk.index('if(!prow.ino)',i)],'the lookup op does not map the exhausted lookup'
# 2. unlink's and rename's victim lookups, and the sticky and rename name reads, keep BUSY (real client code, stubbed transport)
assert 'efs_client_victim_lookup' in fn(ops,'victim_observe')
body=fn(ir,'efs_client_rpc_lookup_parent')+fn(ir,'efs_client_rpc_lookup')+fn(ir,'efs_client_victim_lookup')
assert 'NO_QUORUM' not in body and 'getattr_exhausted' not in body
pre=r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include "efs/protocol.h"
#include "client_internal.h"
struct efs_client g_client;
__thread int efs_client_row_uncached;
static int rc;
static int rpc_send_recv_owner(uint64_t ino,int type,void *q,unsigned n,int reply,void*out,unsigned cap){
 (void)ino;(void)type;(void)q;(void)n;(void)reply;(void)out;(void)cap;return rc;}
static int rpc_status_to_efs(int st){return -st;}
static void rpc_learn_leader(struct efs_msg_inode_reply*r){(void)r;}
void efs_client_lookup_note(const struct efs_inode*r){(void)r;}
'''
main=r'''
int main(void){
 struct efs_inode a,b;struct efs_victim v;
 rc=EFS_ERR_BUSY;assert(efs_client_rpc_lookup_parent(1,2,"x",&a,&b)==EFS_ERR_BUSY);
 assert(efs_client_rpc_lookup(1,2,"x",&a)==EFS_ERR_BUSY);
 assert(efs_client_victim_lookup(2,"x",&v)==EFS_ERR_BUSY); /* unlink() and rename() victims */
 rc=EFS_ERR_NOT_PRIMARY;assert(efs_client_victim_lookup(2,"x",&v)==EFS_ERR_NOT_PRIMARY);
 return 0;
}
'''
assert build(pre+body+main,['-I'+str(R/'include'),'-I'+str(R/'src/client'),'-I'+str(R/'src')])==0
print('PASS K204 lookup: the lookup op maps an exhausted lookup to EIO; unlink, rmdir and rename victim lookups keep EBUSY (the second half is a guard)')
