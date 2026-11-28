#!/usr/bin/env python3
"""Append reservation-tail contract probe (exit 1 means FAIL/OPEN).
Default checkout is this script's repository; optionally pass another checkout.
--case partial (default), zero, unit, success. --api buf (default), scalar.
Production admitted wrapper/reserve/burst/local EOF; modeled RPC/session/store.
No physical I/O failure, mounted filesystem, owner protocol, or failover claim.
"""
from pathlib import Path
import argparse,ast,os,shlex,subprocess,sys,tempfile
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('checkout',nargs='?',type=Path,default=Path(__file__).resolve().parents[3])
parser.add_argument('--case',choices=['partial','zero','unit','success'],default='partial')
parser.add_argument('--api',choices=['buf','scalar'],default='buf')
args=parser.parse_args()
root=args.checkout.resolve();sys.path.insert(0,str(root/'tests'))
fixture=root/'tests/test_append_reserve_budget.py'
module=ast.parse(fixture.read_text());nodes=[]
for node in module.body:
    nodes.append(node)
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='code' for t in node.targets):break
ns={'__file__':str(fixture)}
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(fixture),'exec'),ns)
code=ns['code'];code=code[:code.index('int main(void)')]
code=code.replace('static uint64_t cached_size;','static uint64_t cached_size,owner_end=100;static int pins;')
code=code.replace('*start=100;*end=100+len;return EFS_OK;','*start=owner_end;owner_end+=len;*end=owner_end;return EFS_OK;')
code=code.replace('static void efs_client_stage_pin(efs_ino_t ino) {(void)ino;}','static void efs_client_stage_pin(efs_ino_t ino) {(void)ino;pins++;}')
code+=r'''
#include <fcntl.h>
struct fuse_file_info {int flags;};
struct fuse_bufvec {size_t size;};
static size_t fuse_buf_size(struct fuse_bufvec *buf){return buf->size;}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi,int ignored){(void)fi;(void)ignored;return 1;}
static int virt_kind(efs_ino_t ino){(void)ino;return 0;}
static int fuse_odirect_unaligned(struct fuse_file_info *fi,off_t off,size_t size){(void)fi;(void)off;(void)size;return 0;}
static int fuse_stat_errno(int rc){return rc;}
static void efs_client_stage_unpin(efs_ino_t ino){assert(ino==1);pins--;}
static size_t modeled_accepted,begun_size,ended_size;static off_t begun_off,ended_off,store_off[2];static int store_calls,unit_calls;
static int fuse_unit_begin(efs_ino_t ino,uint64_t off,size_t size,int append){assert(ino==1&&append);begun_off=off;begun_size=size;unit_calls++;if(CASE==2 && unit_calls==1)return -ENOMEM;return 0;}
static void efs_client_unit_end(efs_ino_t ino,uint64_t off,size_t size){assert(ino==1);ended_off=off;ended_size=size;}
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf,size_t size,off_t off,efs_ino_t ino,int append){
 (void)buf;assert(ino==1&&append);store_off[store_calls]=off;
 efs_client_stage_unpin(ino);efs_buf_pressure_unlock(append_mu(ino));
 if(store_calls++==0){modeled_accepted=(CASE==0?4:CASE==3?8:0);return CASE==3?8:-EIO;}
 modeled_accepted+=size;return (int)size;
}
'''
wrapper=ns['fn']('efs_fuse_write_buf_admitted_run_inner' if args.api=='buf' else 'efs_fuse_write_admitted_run_inner')
if args.api=='scalar':
    code+='static int efs_fuse_write_store(const char *path,const char *buf,size_t size,off_t off,efs_ino_t ino,int append){(void)path;(void)buf;return efs_fuse_write_buf_store(NULL,size,off,ino,append);}'
code+=wrapper
code+=r'''
int main(void){
 reset();pthread_mutex_unlock(&stripe);accept_after=1;
 struct fuse_file_info fi={O_APPEND};struct fuse_bufvec input={8};
 int first=efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi);
 size_t accepted=CASE==0?4:CASE==3?8:0;
 assert(first==(CASE==2?-ENOMEM:CASE==3?8:-EIO)&&modeled_accepted==accepted);
 if(CASE==2){assert(store_calls==0);store_calls=1;}else assert(store_off[0]==100);
 assert(begun_size==8&&!pins);if(CASE!=2)assert(ended_size==8&&begun_off==ended_off);free_stripe();
 /* Immediate next append does not meet the 32-write/1s publish threshold. */
 accept_after=calls+1;input.size=2;
 int second=efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi);
 assert(second==2&&modeled_accepted==accepted+2&&!pins);
 assert(begun_size==2&&ended_size==2&&begun_off==ended_off&&flush_calls==0);free_stripe();
 if(store_off[1]!=(off_t)(100+accepted) || cached_size!=102+accepted || owner_end!=102+accepted){
  printf("FAIL/OPEN: case=%d accepted=%zu; nextappend=%llu expected=%zu; reflectedEOF=%llu expected=%zu; ownerend=%llu\n",CASE,accepted,(unsigned long long)store_off[1],100+accepted,(unsigned long long)cached_size,102+accepted,(unsigned long long)owner_end);
  return 1;
 }
 puts("PASS: append offset and EOF match accepted-byte contract");return 0;
}
'''
if args.api=='scalar':
    code=code.replace('static size_t fuse_buf_size(struct fuse_bufvec *buf){return buf->size;}','')
    code=code.replace('efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi)',
                      'efs_fuse_write_admitted_run_inner(NULL,NULL,input.size,0,&fi)')
code='#define CASE '+str(['partial','zero','unit','success'].index(args.case))+'\n'+code
with tempfile.TemporaryDirectory(prefix='efs-append-short-') as tmp:
    p=Path(tmp)/'repro.c';p.write_text(code);binary=p.with_suffix('')
    compiled=subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(binary)])
    if compiled.returncode: sys.exit(2)
    sys.exit(subprocess.run([str(binary)],timeout=5).returncode)
