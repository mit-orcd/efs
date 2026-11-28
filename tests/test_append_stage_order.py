#!/usr/bin/env python3
"""Actual reserve loop: no prepared acceptor across retry/drain/abandon waits."""
from pathlib import Path
import ast,os,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
fixture=root/'tests/test_append_reserve_budget.py'
nodes=[]
for node in ast.parse(fixture.read_text()).body:
    nodes.append(node)
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='code' for t in node.targets):break
ns={'__file__':str(fixture)}
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(fixture),'exec'),ns)
c=ns['code'].split('int main(void)')[0]
c=c.replace('struct efs_append_stage {int unused;};','struct efs_append_stage {int unused;};\nstatic int stage_active,stage_calls,stage_busy,stage_drain;')
c=c.replace('static int efs_client_append_stage_enter(struct efs_append_stage *p){(void)p;return EFS_OK;}', 'static int efs_client_append_stage_enter(struct efs_append_stage *p){assert(p&&!stage_active);stage_calls++;if(stage_busy){stage_busy--;return EFS_ERR_BUSY;}if(stage_drain){stage_drain--;return -99;}stage_active=1;return EFS_OK;}')
c=c.replace('static void efs_client_append_stage_leave(struct efs_append_stage *p){(void)p;}', 'static void efs_client_append_stage_leave(struct efs_append_stage *p){assert(p&&stage_active);stage_active=0;}')
c=c.replace('static void usleep(unsigned micros) {','static void usleep(unsigned micros) {assert(!stage_active);')
c=c.replace('(void)ino;assert(len==8', '(void)ino;assert(!stage_active);assert(len==8')
# K170: no identity is held across the flush (it may wait for cache room).
c=c.replace('assert(open_ref.append_publishing);','assert(!stage_active&&!inflight);')
c+=r'''
static void finish(struct efs_append_stage *stage){
 assert(stage_active);efs_client_append_stage_leave(stage);pthread_mutex_unlock(&stripe);free_stripe();
}
int main(void){
 struct efs_append_stage stage={0};off_t off;
 reset();accept_after=1;stage_busy=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&off==100&&calls==1&&stage_calls==2&&sleeps==1&&!cached_size);
 finish(&stage);
 reset();stage_calls=0;accept_after=1;stage_drain=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==1&&flush_calls==1&&stage_calls==2&&!cached_size);
 assert(begins==2&&ends==2&&probes==1&&!inflight); /* a fresh identity, probed */
 finish(&stage);
 reset();stage_calls=0;accept_after=3;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==3&&stage_calls==3&&sleeps==2&&!cached_size);
 finish(&stage);
 reset();foreign_calls=1;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==2&&abandons==1&&!cached_size);
 finish(&stage);
 reset();deadline=1050;foreign_calls=1;probe_foreign=100000;
 assert(append_reserve_offset(1,8,&off,&stage)==-EIO&&calls==1&&probes>0&&!stage_active);free_stripe();
 reset();stage_busy=100000;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&!calls&&!abandons&&!stage_active);free_stripe();stage_busy=0;
 /* K171: a refused stage is not one of the 400 attempts: the deadline ends it. */
 reset();stage_calls=0;deadline=now+30000;stage_busy=1000;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==1&&stage_calls==1001&&sleeps==1000&&now==3000);
 finish(&stage);
 reset();stage_calls=0;deadline=now+30000;stage_busy=100000;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&now==deadline&&stage_calls==15000&&!calls&&!abandons&&!stage_active);free_stripe();
 reset();stage_calls=0;deadline=0; /* no deadline: the attempt count still ends it */
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&stage_calls==400&&!calls&&!abandons&&!stage_active);free_stripe();stage_busy=0;
 reset();rpc_fail=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,&stage)==-EIO&&!stage_active&&abandons==1&&!cached_size);free_stripe();
 puts("prepared reserve: publication/capacity wait, old-unit drain, RPC retry and foreign-owner abandon release own acceptor; grant retains it without reflecting EOF PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-stage-order-') as tmp:
    p=Path(tmp)/'t.c';p.write_text(c)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True,timeout=30)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
