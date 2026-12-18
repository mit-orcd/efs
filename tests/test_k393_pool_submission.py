#!/usr/bin/env python3
"""K393: real K257 dispatch at 64/65, deterministic worker admission only.

Use the K257 dirty snapshots and storage stub. No transport. Move time
100 ms before the final submission and again while it is queued. The
worker's first possible attempt uses the extracted production budget.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import linehooks
from test_k257_rolling_flush import code, fn, root
from sanitize_env import cflags, timeout, wrap


def insert(anchor, replacement):
    global code
    assert code.count(anchor) == 1, anchor
    code = code.replace(anchor, replacement)


attempt = fn('put_fragments_parallel_once')
budget = attempt[attempt.index('    int64_t deadline_ms ='):attempt.index('    if (failed_out)')]
assert 'outer_deadline' in budget
code = code[:code.index('int main(int argc')]
insert('static __thread uint64_t deadline;', linehooks.C + '\nstatic __thread uint64_t deadline;')
insert('static void *chunk_put_worker(void *arg){', r'''
static uint64_t target_time,submitted,job_end,entry,installed,remaining,first_end;
static unsigned starts,batches,scope_seen;
static int mutant;
static void before_last(uint32_t ci){
 if(ci+1!=count)return;
 /* No other eligible work crosses the clock jump. The owner's
  * completion mutex is not held at this point. */
 pthread_mutex_lock(&mu);
 while(completions<count-1)pthread_cond_wait(&cv,&mu);
 pthread_mutex_unlock(&mu);
 __atomic_store_n(&fake_now,1100,__ATOMIC_RELEASE);
}
static void *chunk_put_worker(void *arg){
 struct chunk_put_job *observed=arg;
 if(observed->ci+1==count){
''' + budget + r'''
  assert(deadline_ms>(int64_t)entry);
  remaining=deadline_ms-entry;
 }
''')
# Inject the same delay before dispatch. The batch deadline is already
# fixed, whereas the rolling job still has to choose its own deadline.
insert('    uint64_t deadline = previous || efs_wait_current() ?', '''
    ++starts;
    before_last(job->ci);
    uint64_t deadline = previous || efs_wait_current() ?''')
insert('    uint64_t deadline = previous || scope ?', '''
    ++batches;
    uint64_t deadline = previous || scope ?''')
insert('        put_pool_submit(&jobs[i], &bp, deadline, base + (int)i);', '''
    {
        before_last(jobs[i].ci);
        put_pool_submit(&jobs[i], &bp, deadline, base + (int)i);
    }''')
# Queue insertion is under the shard lock. The worker cannot dequeue
# before the fake clock advances, even with an immediate wakeup.
insert('    g_put_sh[si].count++;', '''
    g_put_sh[si].count++;
    if(!job->ci) first_end=job->deadline;
    if(job->ci+1==count){
        submitted=report_clock_ms();
        job_end=job->deadline;
        __atomic_store_n(&fake_now,target_time,__ATOMIC_RELEASE);
    }''')
insert('        efs_client_rpc_set_deadline_ms(job->deadline);', '''
        efs_client_rpc_set_deadline_ms(mutant && job->ci+1==count ?
            report_clock_ms()+EFS_IO_TIMEOUT_MS : job->deadline);
        if(job->ci+1==count){
            entry=report_clock_ms();
            installed=efs_client_rpc_deadline_ms();
            scope_seen=efs_wait_current()!=NULL;
        }''')
code += r'''
int main(int argc,char **argv){
 assert(argc==7 && EFS_WRITE_PIPELINE==64);
 mode=11; count=atoi(argv[1]); owned=atoi(argv[2]);
 int inherited=atoi(argv[3]),scoped=atoi(argv[4]),delta=atoi(argv[5]);
 mutant=atoi(argv[6]);
 alarm(8);
 __atomic_store_n(&fake_now,1000,__ATOMIC_RELEASE);
 struct efs_wait_scope scope;
 if(scoped)efs_wait_scope_enter(&scope,0);
 uint64_t caller=inherited?9000:0;
 deadline=caller;
 uint64_t expected=caller?caller:scoped?0:count==64?31000:31100;
 target_time=(expected?expected:31100)+delta;
 flush(NULL);
 assert(g_put_pool.ready);
 __atomic_store_n(&g_put_pool.shutdown,1,__ATOMIC_RELEASE);
 for(int i=0;i<g_put_pool.nworkers;i++){
  pthread_mutex_lock(&g_put_sh[i].mu);
  pthread_cond_broadcast(&g_put_sh[i].cv);
  pthread_mutex_unlock(&g_put_sh[i].mu);
 }
 for(int i=0;i<g_put_pool.nworkers;i++)assert(!pthread_join(g_put_pool.tids[i],NULL));
 if(scoped)efs_wait_scope_leave(&scope);
 int expired=expected && entry>=expected;
 printf("n=%u owned=%u scoped=%d caller=%llu path=%s firstD=%llu submitted=%llu jobD=%llu entry=%llu installed=%llu remaining=%llu callback=%u rc=%d delta=%d\n",
        count,owned,scoped,(unsigned long long)caller,starts?"start":"run",
        (unsigned long long)first_end,(unsigned long long)submitted,
        (unsigned long long)job_end,(unsigned long long)entry,(unsigned long long)installed,
        (unsigned long long)remaining,sent[count-1],result[0],delta);
 fflush(stdout);
 assert(starts==(count==65?65u:0u) && batches==(count==64));
 assert(first_end==(caller?caller:scoped?0:31000));
 assert(submitted==1100 && entry==target_time && deadline==caller && scope_seen==(unsigned)scoped);
 assert(job_end==expected);
 if(installed!=expected){fprintf(stderr,"K393 worker deadline reset\n");return 73;}
 assert(sent[count-1]==(unsigned)!expired && started==count-expired);
 assert(remaining==(expired?0:expected?expected-entry:EFS_IO_TIMEOUT_MS));
 assert(result[0]==(expired?EFS_ERR_BUSY:EFS_OK));
 assert(!live && made==count && freed==count && completions==count);
 assert(clean[0][count-1]==(unsigned)!expired);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k393-pool-') as d:
    src = Path(d) / 'budget.c'
    src.write_text(code)
    exe = src.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   ['-std=gnu11', '-pthread', '-DEFS_WAIT_HOOKS', '-Wall', '-Wextra', '-Werror',
                    '-I'+str(root/'include'), '-I'+str(root/'src/client'), str(src),
                    str(root/'src/client/progress.c'), '-o', str(exe)], check=True)
    for n in (64, 65):
        for owned in (0, 1):
            for inherited in (0, 1):
                for scoped in (0, 1):
                    # Also match the 64-job worker entry timestamps exactly.
                    offsets = [-1, 0, 1]
                    if n == 65 and not inherited and not scoped:
                        offsets.extend([-101, -100, -99])
                    for delta in offsets:
                        args = [n, owned, inherited, scoped, delta, 0]
                        subprocess.run(wrap()+[str(exe), *map(str,args)], check=True, timeout=timeout(10))
        bad = subprocess.run(wrap()+[str(exe),str(n),'1','1','0','0','1'],
                             capture_output=True, text=True, timeout=timeout(10))
        print('mutant', bad.returncode, bad.stdout.strip(), bad.stderr.strip())
        assert bad.returncode==73 and 'K393 worker deadline reset' in bad.stderr
