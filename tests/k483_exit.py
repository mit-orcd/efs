#!/usr/bin/env python3
"""K483. Hold two callbacks and terminate a simulated multithreaded session.
Exercise the actual registered callbacks, loop wrapper and observer. The
session exit flag and callback bodies stand in for libfuse and the server.
"""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
src = (root / 'src/client/efs_fuse/main.c').read_text()
decls = src + '\n' + (root / 'src/client/efs_fuse/ll_run.h').read_text()
table = src.split('static const struct fuse_lowlevel_ops efs_ll_ops = {')[1].split('\n};')[0]
ops = dict(re.findall(r'^\s*\.(\w+) = (\w+),', table, re.M))
callbacks = [op for op in ops if op not in ('init', 'destroy')]
start = src.index('    efs_client_size_cut_hook = ll_inval_cut;')
loop = src[src.index('\n', start):src.index('    efs_delegation_stop_callbacks();', start)]
watch = ''
if 'static unsigned active_callbacks;' in src:
    watch = src[src.index('static unsigned active_callbacks;'):src.index('static const struct fuse_lowlevel_ops efs_ll_ops = {')]
    assert all(ops[name] == 'counted_' + name for name in callbacks)
    assert 'fuse_session_exited(' in watch and 'pthread_join(' in loop

source = r'''
#include "efs/condclock.h"
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <errno.h>
typedef unsigned long long fuse_ino_t;
typedef void *fuse_req_t;
struct fuse_file_info;
struct fuse_bufvec;
struct fuse_forget_data;
struct fuse_session { int exited; };
static struct fuse_session session, *g_fuse_se = &session;
static int entered, release_calls;

static void stop(int sig) {
    __atomic_store_n(&session.exited, sig, __ATOMIC_RELEASE);
}
static int fuse_session_exited(struct fuse_session *se) {
    return __atomic_load_n(&se->exited, __ATOMIC_ACQUIRE);
}
static void held(void) {
    __atomic_add_fetch(&entered, 1, __ATOMIC_RELEASE);
    while (!__atomic_load_n(&release_calls, __ATOMIC_ACQUIRE))
        usleep(1000);
}
'''
for op in callbacks:
    sig = re.search(r'\bvoid ll_' + op + r'\(([^;{]*)\)', decls)
    assert sig, op
    source += 'static void ll_' + op + '(' + sig[1] + ') { held(); }\n'
source += watch
source += r'''
static void *call(void *arg) {
    if (arg)
        READ_BODY(NULL, 1, 1, 0, NULL);
    else
        SYNC_BODY(NULL, 1, 0, NULL);
    return NULL;
}
static int fuse_session_loop_mt(struct fuse_session *se, int idle) {
    if (idle) {
        raise(SIGTERM);
        return 0;
    }
    pthread_t a, b;
    assert(!pthread_create(&a, NULL, call, se) && !pthread_create(&b, NULL, call, NULL));
    while (__atomic_load_n(&entered, __ATOMIC_ACQUIRE) != 2)
        usleep(1000);
    fprintf(stderr, "two held, SIGTERM\n");
    raise(SIGTERM);
    assert(fuse_session_exited(se));
    usleep(300000);
    fprintf(stderr, "releasing calls\n");
    __atomic_store_n(&release_calls, 1, __ATOMIC_RELEASE);
    pthread_join(a, NULL);
    pthread_join(b, NULL);
    return 17;
}
static int run(int config) {
    int ret;
'''.replace('READ_BODY', ops['read']).replace('SYNC_BODY', ops['fsync']) + loop + r'''
    fprintf(stderr, "loop returned %d\n", ret);
    return ret;
}
int main(void) {
    signal(SIGTERM, stop);
    assert(run(0) == 17);
    session.exited = 0;
    assert(run(1) == 0);
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp, 'watch.c')
    p.write_text(source)
    exe = p.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-O2', '-pthread', '-Iinclude', p, '-o', exe], cwd=root, check=True)
    log = subprocess.run([exe], check=True, timeout=5, capture_output=True, text=True).stderr
    print(log, end='')
    line = 'waiting for 2 active FUSE calls'
    assert log.count('active FUSE call') == 1 and line in log, 'need one immediate count'
    assert log.index('SIGTERM') < log.index(line) < log.index('releasing calls') < log.index('loop returned')
print('K483 PASS: held read and fsync counted, idle exit silent')
