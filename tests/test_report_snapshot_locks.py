#!/usr/bin/env python3
"""Actual REPORT guards: unrelated files progress, owned rows remain excluded."""
from pathlib import Path
import os, re, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
s = Path(os.getenv('EFS_REPORT_SNAPSHOT_SOURCE', root/'src/client/write.c')).read_text()
def function(name):
    a = s.index('static void '+name+'(')
    return s[a:s.index('\n}', a)+2]
if 'static void report_snapshot_lock(' in s:
    guards = function('report_snapshot_lock')+'\n'+function('report_snapshot_unlock')
    run = s[s.index('static int report_dirty_ino_run('):s.index('\nint efs_client_report_dirty_ino(')]
    assert 'efs_client_table_lock();' not in run and 'efs_client_table_unlock();' not in run
    assert run.count('report_snapshot_lock(only_ino);') == 3
    # Four exits plus the W77 unit-shaping refusal (NOMEM) under the lock; the
    # publication slot is waited for before the lock is taken.
    assert run.count('report_snapshot_unlock(only_ino);') == 5
    # K171: a publication that kept its records asks for a drain after a pause,
    # one that applied them at once, and each only after the slot is free.
    assert run.count('report_drain_again(100);') == 3
    assert len(re.findall(r'report_snapshot_unlock\(only_ino\);\n\s+report_drain_again\(100\);', run)) == 3
    assert re.search(r'if \(rc == EFS_OK\) \{\n\s+report_drain_again\(10\);\n\s+report_ask_failed\(\);\n\s+\}\n    \} else', run)
else:
    # The old production caller used these whole-table guards for every inode.
    guards = 'static void report_snapshot_lock(efs_ino_t ino){(void)ino;efs_client_table_lock();}\nstatic void report_snapshot_unlock(efs_ino_t ino){(void)ino;efs_client_table_unlock();}'
count = count_run = abort_case = ''
if sys.platform.startswith('linux'):
    # K224: the real owner check (glibc), so a direct idx_mu hold is seen; elsewhere it is a no-op and the case is skipped.
    assert 'static void idx_mu_not_mine(' in s
    owner_check = ('#include <sys/syscall.h>\n#include <unistd.h>\n#include <stdlib.h>\n#include <sys/wait.h>\n#include <signal.h>\n'
                   + function('idx_mu_not_mine') + '\n')
    abort_case = (' {pid_t pid=fork();assert(pid>=0);if(!pid){pthread_mutex_lock(&g_client.idx_mu);dcache_uncount_extra(ino);_exit(0);}'
                  'int st;assert(waitpid(pid,&st,0)==pid);assert(WIFSIGNALED(st)&&WTERMSIG(st)==SIGABRT);}\n')
else:
    owner_check = '#define idx_mu_not_mine() ((void)0) /* K224 */\n'
assert 'static void dcache_uncount_extra(' in s, 'K224: dcache_uncount_extra is gone'
if 'static void dcache_uncount_extra(' in s:
    # K224: a dirty chunk's count is dropped under idx_mu, inside the REPORT guards (either kind) or outside them.
    count = r'''
static int counted;
static void efs_export_present_add(int *ex,efs_ino_t ino,int which,int delta){(void)ex;(void)ino;(void)which;assert(delta==-1);
 assert(pthread_mutex_trylock(&g_client.idx_mu)==EBUSY);counted++;}
''' + function('dcache_uncount_extra') + '\n'
    count_run = ('dcache_uncount_extra(ino);report_snapshot_lock(ino);dcache_uncount_extra(ino);report_snapshot_unlock(ino);'
                 'report_snapshot_lock(0);dcache_uncount_extra(ino);report_snapshot_unlock(0);dcache_uncount_extra(ino);'
                 'assert(counted==4);assert(!pthread_mutex_trylock(&g_client.idx_mu));pthread_mutex_unlock(&g_client.idx_mu);')
reads = read_run = ''
assert 'static int report_get_chunk(' in s and 'static int report_get_inode(' in s, 'K224: the table-read helpers are gone'
if 'static int report_get_chunk(' in s:
    # K224: each table read of a snapshot holds idx_mu: a per-file one all through, a whole-set one for that read.
    def reader(name):
        a = s.index('static int ' + name + '(')
        return s[a:s.index('\n}', a)+2]
    run = s[s.index('static int report_dirty_ino_run('):s.index('\nint efs_client_report_dirty_ino(')]
    assert not re.findall(r'\befs_export_get_\w+\(', run) and run.count('report_get_chunk(') == 2 and run.count('report_get_inode(') == 2
    reads = r'''
struct efs_chunk_entry;struct efs_inode;
static int rows;
static int efs_export_get_chunk(int *ex,efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *ce){(void)ex;(void)ino;(void)ci;(void)ce;
 assert(pthread_mutex_trylock(&g_client.idx_mu)==EBUSY);rows++;return 7;}
static int efs_export_get_inode(int *ex,efs_ino_t ino,struct efs_inode *in){(void)ex;(void)ino;(void)in;
 assert(pthread_mutex_trylock(&g_client.idx_mu)==EBUSY);rows++;return 9;}
''' + reader('report_get_chunk') + '\n' + reader('report_get_inode') + '\n'
    read_run = ('for(int whole=0;whole<2;whole++){efs_ino_t only=whole?0:ino;report_snapshot_lock(only);'
                'assert(report_get_chunk(only,ino,0,0)==7&&report_get_inode(only,ino,0)==9);'
                'assert((pthread_mutex_trylock(&g_client.idx_mu)==EBUSY)==!whole);if(whole)pthread_mutex_unlock(&g_client.idx_mu);'
                'report_snapshot_unlock(only);}assert(rows==4);')

# K224: a whole-set snapshot takes idx_mu per table read, never across the set (devel before K224 took none).
WHOLE = 'exercise(0,&g_client.idx_mu,1);'
code = r'''
#include "efs/common.h"
#include <assert.h>
#include <pthread.h>
#include <errno.h>
#include <time.h>
#include <stdio.h>
static struct {pthread_mutex_t lock,idx_mu,dir[64];int export;} g_client;
void efs_client_lock_dir(efs_ino_t ino){pthread_mutex_lock(&g_client.dir[efs_ino_lock_slot(ino,64)]);}
void efs_client_unlock_dir(efs_ino_t ino){pthread_mutex_unlock(&g_client.dir[efs_ino_lock_slot(ino,64)]);}
static void efs_client_table_lock(void){pthread_mutex_lock(&g_client.lock);for(unsigned i=0;i<64;i++)pthread_mutex_lock(&g_client.dir[i]);}
static void efs_client_table_unlock(void){for(unsigned i=64;i-->0;)pthread_mutex_unlock(&g_client.dir[i]);pthread_mutex_unlock(&g_client.lock);}
static __thread int t_report_idx __attribute__((unused)); /* K224 */
''' + owner_check + guards + '\n' + count + reads + r'''
static pthread_mutex_t progress=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int ready,entered;
static void *snapshot(void *arg){
 pthread_mutex_lock(&progress);ready=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&progress);
 report_snapshot_lock(*(efs_ino_t*)arg);
 pthread_mutex_lock(&progress);entered=1;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&progress);
 report_snapshot_unlock(*(efs_ino_t*)arg);return NULL;
}
static int wait_entered(unsigned ms){struct timespec until;clock_gettime(CLOCK_REALTIME,&until);until.tv_nsec+=(long)ms*1000000L;until.tv_sec+=until.tv_nsec/1000000000L;until.tv_nsec%=1000000000L;
 pthread_mutex_lock(&progress);while(!ready)pthread_cond_wait(&cv,&progress);
 while(!entered){int rc=pthread_cond_timedwait(&cv,&progress,&until);if(rc==ETIMEDOUT)break;assert(!rc);}
 int done=entered;pthread_mutex_unlock(&progress);return done;}
static void exercise(efs_ino_t ino,pthread_mutex_t *held,int allowed){pthread_t thread;ready=entered=0;pthread_mutex_lock(held);
 assert(!pthread_create(&thread,NULL,snapshot,&ino));assert(wait_entered(allowed?2000:30)==allowed);
 pthread_mutex_unlock(held);assert(!pthread_join(thread,NULL));assert(entered);
 assert(!pthread_mutex_trylock(&g_client.lock));pthread_mutex_unlock(&g_client.lock);
 assert(!pthread_mutex_trylock(&g_client.idx_mu));pthread_mutex_unlock(&g_client.idx_mu);
 for(unsigned i=0;i<64;i++){assert(!pthread_mutex_trylock(&g_client.dir[i]));pthread_mutex_unlock(&g_client.dir[i]);}
}
int main(void){pthread_mutex_init(&g_client.lock,NULL);pthread_mutex_init(&g_client.idx_mu,NULL);for(unsigned i=0;i<64;i++)pthread_mutex_init(&g_client.dir[i],NULL);
 efs_ino_t ino=4097,other=8193;while(efs_ino_lock_slot(ino,64)==efs_ino_lock_slot(other,64))other+=4096;
 exercise(ino,&g_client.dir[efs_ino_lock_slot(other,64)],1); /* unrelated long write */
 exercise(ino,&g_client.dir[efs_ino_lock_slot(ino,64)],0); /* same-file writer */
 exercise(ino,&g_client.idx_mu,0); /* table/slab mutation */
 exercise(0,&g_client.dir[efs_ino_lock_slot(other,64)],0); /* whole-set snapshot */
 ''' + WHOLE + count_run + read_run + abort_case + r'''
 puts("REPORT snapshots: unrelated-file progress, same-file/index exclusion, whole-set coverage and complete unlock PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-locks-') as d:
    p = Path(d)/'test.c'; p.write_text(code)
    flags = ['-fsanitize=address,undefined'] if os.getenv('EFS_TEST_SANITIZE') == '1' else []
    subprocess.run(['cc',*flags,'-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
