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
def sub(old,new):
    global c
    assert old in c,old  # the fixture is another test's: a stub that moved must fail here, not silently stay
    c=c.replace(old,new)
sub('struct efs_append_stage {int unused;};','struct efs_append_stage {int unused;};\nstatic int stage_active,stage_calls,stage_busy,stage_drain,stage_drain_from;')
sub('static int efs_client_append_stage_enter(struct efs_append_stage *p){(void)p;return stage_again?-99:EFS_OK;}', 'static int efs_client_append_stage_enter(struct efs_append_stage *p){assert(p&&!stage_active);stage_calls++;NO_UNSENT_IDENTITY;if(stage_busy){stage_busy--;return EFS_ERR_BUSY;}if(stage_drain&&stage_calls>=stage_drain_from){stage_drain--;return -99;}stage_active=1;return EFS_OK;}')
sub('static void efs_client_append_stage_leave(struct efs_append_stage *p){(void)p;}', 'static void efs_client_append_stage_leave(struct efs_append_stage *p){assert(p&&stage_active);stage_active=0;}')
sub('static void usleep(unsigned micros) {','static void usleep(unsigned micros) {assert(!stage_active);')
sub('(void)ino;assert(len==8', '(void)ino;assert(!stage_active);assert(len==8')
sub('assert(stage_again?!strcmp(c,"reserve"):!!open_ref.append_pub);','(void)c;assert(!stage_active&&unit_waits==(unsigned)flush_calls);')
sub('(void)ino;assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);unit_waits++;','(void)ino;assert(!stage_active&&unit_waits==(unsigned)flush_calls);assert(!pthread_mutex_trylock(&stripe.m));pthread_mutex_unlock(&stripe.m);unit_waits++;')
sub('id_waits++;last_wait','assert(!stage_active);id_waits++;last_wait')
assert 'assert(!stage_active);id_waits++' in c
# K191: no stage through the wait for an owed abandon, nor into the final one
for old in ('assert(ino==1 && owed_now && !file_held && !inflight);','assert(o==&owe_rec && inflight==1 && file_held);'):
    assert old in c
    c=c.replace(old,'assert(!stage_active);'+old)
fw=(root/'src/client/efs_fuse/write.c').read_text()
a=fw.index('static int fuse_write_errno(')
c+=fw[a:fw.index('\n}',a)+2].replace('const struct fuse_file_info *fi','int nonblock').replace('!(fi && (fi->flags & O_NONBLOCK))','!nonblock')+'\n'
c+=r'''
static void finish(struct efs_append_stage *stage){
 assert(stage_active);efs_client_append_stage_leave(stage);pthread_mutex_unlock(&stripe.m);free_stripe();
}
int main(void){
 struct efs_append_stage stage={0};off_t off;
 /* Units or cached bytes in the way: wait for their writers, publish, enter again. */
 reset();stage_calls=0;accept_after=1;stage_drain=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==1&&unit_waits==1&&flush_calls==1&&stage_calls==2&&!sleeps&&!cached_size);
 finish(&stage);
 /* K272: a queued write-back job has not grown the file yet: publish before the stage is entered. */
 reset();stage_calls=0;accept_after=1;wb_queued=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==1&&unit_waits==1&&flush_calls==1&&stage_calls==1);
 finish(&stage);
 reset();stage_calls=0;accept_after=3;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==3&&stage_calls==3&&sleeps==2&&!cached_size);
 finish(&stage);
 reset();foreign_calls=1;accept_after=2;
 assert(!append_reserve_offset(1,8,&off,&stage)&&calls==2&&abandons==1&&!cached_size);
 finish(&stage);
 reset();deadline=2050;foreign_calls=1;probe_foreign=100000;
 assert(append_reserve_offset(1,8,&off,&stage)==-EIO&&calls==1&&probes>0&&!stage_active);free_stripe();
 /* K191: refused for too little time left, the stage is let go and nothing is sent. */
 reset();stage_calls=0;deadline=now+EFS_RPC_ANSWER_MS-1;accept_after=1;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&stage_calls==1&&!calls&&!begins&&!abandons&&!stage_active);free_stripe();
 /* K171: a refused stage waited for the file's slot to its end: it ends the
  * write at once, nothing asked of the owner. */
 reset();stage_calls=0;deadline=now+30000;stage_busy=1;accept_after=1;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&stage_calls==1&&!calls&&!sleeps&&!abandons&&!stage_active&&now==1000);free_stripe();stage_busy=0;
 /* Writes that keep taking units cannot keep the reserve for ever: each round counts. */
 reset();stage_calls=0;deadline=now+30000;stage_drain=100000;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&stage_calls==400&&unit_waits==400&&flush_calls==400&&!calls&&!stage_active);free_stripe();
 /* A wait or a publication that gives up ends it, before any request. */
 reset();stage_calls=0;stage_drain=1;unit_rc=EFS_ERR_BUSY;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&!flush_calls&&!calls&&!stage_active);free_stripe();
 /* A BUSY reservation, then old units: the sent identity is fenced and freed
  * before the wait; a publication that then gives up leaves nothing, EAGAIN. */
 reset();stage_calls=0;deadline=now+30000;accept_after=2;stage_drain=1;stage_drain_from=2;flush_rc=EFS_ERR_BUSY;
 assert(append_reserve_offset(1,8,&off,&stage)==-EAGAIN&&calls==1&&abandons==1&&bounded_abandons==1&&begins==ends&&!inflight&&!stage_active);free_stripe();stage_drain_from=0;
 reset();stage_calls=0;stage_drain=1;flush_rc=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,&stage)==-EIO&&flush_calls==1&&!calls&&!stage_active);free_stripe();
 reset();rpc_fail=EFS_ERR_IO;
 assert(append_reserve_offset(1,8,&off,&stage)==-EIO&&!stage_active&&abandons==1&&!cached_size);free_stripe();
 /* K171: a full window at the take: the stage is left for the sleep, then entered again. */
 reset();stage_calls=0;deadline=now+30000;begin_failure=1;begin_release_after=2;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&id_waits==1&&stage_calls==2&&calls==1);
 finish(&stage);
 /* K191: an owed file lets the stage go for the wait and enters again after it. */
 reset();stage_calls=0;deadline=now+30000;owed_now=1;accept_after=1;
 assert(!append_reserve_offset(1,8,&off,&stage)&&owed_waits==1&&stage_calls==2&&calls==1);
 finish(&stage);
 /* K574: a taken-back part whose upload is out past the wait's bound. The stage answers AGAIN, the "reserve" flush
  * waits the bound out (30 s here) and gives up BUSY: one round, nothing staged or reserved, and never 0. write()
  * returns -1 EIO on a blocking descriptor, EAGAIN with O_NONBLOCK. */
 reset();stage_calls=0;deadline=now+120000;stage_drain=100000;flush_takes=30000;flush_rc=EFS_ERR_BUSY;
 {uint64_t from=now;int rc=append_reserve_offset(1,8,&off,&stage);
  assert(rc==-EAGAIN&&stage_calls==1&&unit_waits==1&&flush_calls==1&&!calls&&!begins&&!stage_active&&now-from==30000);
  assert(fuse_write_errno(rc,0)==-EIO&&fuse_write_errno(rc,1)==-EAGAIN);}free_stripe();stage_drain=0;flush_takes=0;
 puts("prepared reserve: slot refusal ends it, counted old-unit drain after its writers, RPC retry and foreign-owner abandon release own acceptor; grant retains it without reflecting EOF PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-stage-order-') as tmp:
    p=Path(tmp)/'t.c';p.write_text(c)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'),'-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True,timeout=30)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
