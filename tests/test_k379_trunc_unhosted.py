#!/usr/bin/env python3
"""K379: the inode group's leader hosts only its own metadata group. The truncate pass must still propose the sweep
on both groups, and must never read a lane stamp of the group it does not host."""
import os, subprocess, tempfile
from pathlib import Path
import csrc
from sanitize_env import cflags, wrap, timeout
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','EFS_TRUNC_GC_SOURCE')
a=s.index('struct trunc_pass_result {')
b=s.index('/* ---- W154 rebuild on return',a)
# the stubs of the fairness harness, with a member that hosts one group
stubs=(root/'tests/test_trunc_gc_fairness.py').read_text().split("code=r'''\n",1)[1].split("'''+s[a:b]+r'''")[0]
for old,new in (
    ('static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return 1;}',
     'static uint8_t hosted;static unsigned asked;static int host_hosts(struct efs_raft_host *h,uint8_t group){(void)h;return group==hosted;}'),
    ('uint64_t *out){(void)kv;assert(gen==1&&(active>>lane&1));',
     'uint64_t *out){(void)kv;assert(gen==1&&(active>>lane&1));assert((lane&1?2:0)==hosted);'),
    ('(void)kv;(void)ino;(void)gen;*out=examined[lane]!=0;','(void)kv;(void)ino;(void)gen;assert((lane&1?2:0)==hosted);*out=examined[lane]!=0;'),
    ('(void)kv;(void)ino;(void)gen;*out=examined[lane];','(void)kv;(void)ino;(void)gen;assert((lane&1?2:0)==hosted);*out=examined[lane];'),
    (' if(cmd[0]==EFS_MD_CMD_TRUNC_SWEEP){\n',' if(cmd[0]==EFS_MD_CMD_TRUNC_SWEEP){asked|=1u<<group;\n')):
    assert stubs.count(old)==1,old
    stubs=stubs.replace(old,new)
code=stubs+s[a:b]+r'''
int main(void){struct fake_server server={0};pthread_mutex_init(&server.lock,NULL);struct efs_raft_host h={.s=&server};
 active=3; /* lane 0 in group 0, lane 1 in group 2 */
 for(hosted=0;hosted<=2;hosted+=2){
  asked=0;for(unsigned i=1;i<=N;i++)pending[i]=i==1;
  for(unsigned pass=0;pass<10;pass++)host_gc_trunc_pass(&h,hosted,hosted?2:1);
  if(asked!=(1u<<0|1u<<2)){fprintf(stderr,"K379: leader hosting only group %u proposed no sweep (groups asked 0x%x, want 0x5)\n",hosted,asked);return 1;}
 }
 puts("K379 truncate sweep from a member with one metadata group PASS");
 (void)need;(void)held_row;(void)done;(void)retired;
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k379-') as tmp:
    p=Path(tmp)/'test.c';p.write_text(code)
    exe=str(p.with_suffix(''))
    subprocess.run([os.environ.get('CC','cc'),'-std=gnu11','-g','-Wall','-Wextra','-Werror','-Wno-unused-function',
                    *cflags(),'-I'+str(root/'include'),str(p),'-pthread','-o',exe],check=True)
    subprocess.run(wrap()+[exe],check=True,timeout=timeout(5))
