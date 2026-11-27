#!/usr/bin/env python3
"""OPEN regression: full reservation survives partial store failure through production functions.
Usage: python3 this_file.py /path/to/efs-checkout
Uses the existing reservation harness's modeled RPC/session/backend. Real
admitted wrapper, reserve loop, local-size reflection and burst publication.
A partial-body store ending in EIO is injected. Expected failing test; no mounted claim.
"""
from pathlib import Path
import ast,os,shlex,subprocess,sys,tempfile
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'tests'))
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
static size_t modeled_accepted,begun_size,ended_size;static off_t begun_off,ended_off,store_off[2];static int store_calls;
static int fuse_unit_begin(efs_ino_t ino,uint64_t off,size_t size,int append){assert(ino==1&&append);begun_off=off;begun_size=size;return 0;}
static void efs_client_unit_end(efs_ino_t ino,uint64_t off,size_t size){assert(ino==1);ended_off=off;ended_size=size;}
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf,size_t size,off_t off,efs_ino_t ino,int append){
 (void)buf;assert(ino==1&&append);store_off[store_calls]=off;
 efs_client_stage_unpin(ino);efs_buf_pressure_unlock(append_mu(ino));
 if(store_calls++==0){modeled_accepted=4;return -EIO;}
 modeled_accepted+=size;return (int)size;
}
'''
code+=ns['fn']('efs_fuse_write_buf_admitted_run_inner')
code+=r'''
int main(void){
 reset();pthread_mutex_unlock(&stripe);accept_after=1;
 struct fuse_file_info fi={O_APPEND};struct fuse_bufvec input={8};
 int first=efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi);
 assert(first==-EIO&&modeled_accepted==4&&store_off[0]==100);
 assert(begun_size==8&&ended_size==8&&begun_off==ended_off&&!pins);free_stripe();
 /* Immediate next append does not meet the 32-write/1s publish threshold. */
 accept_after=calls+1;input.size=2;
 int second=efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi);
 assert(second==2&&modeled_accepted==6&&!pins);
 assert(begun_size==2&&ended_size==2&&begun_off==ended_off&&flush_calls==0);free_stripe();
 if(store_off[1]!=104 || cached_size!=106 || owner_end!=106){
  printf("FAIL/OPEN: partial-store EIO accepted4 at100; nextappend=%llu expected104; reflectedEOF=%llu expected106; ownerend=%llu\n",(unsigned long long)store_off[1],(unsigned long long)cached_size,(unsigned long long)owner_end);
  return 1;
 }
 puts("PASS: unused append reservation tail retired before next append");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-short-') as tmp:
    p=Path(tmp)/'repro.c';p.write_text(code);binary=p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(binary)],check=True)
    sys.exit(subprocess.run([str(binary)],timeout=5).returncode)
