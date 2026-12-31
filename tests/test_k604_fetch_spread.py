#!/usr/bin/env python3
"""K604: 8 batches of 8 chunk fetches are spread over the fetch workers.

The shared cursor g_get_pool.rr advances by 1 per batch while a batch takes consecutive workers, so 8 batches of 8
from successive cursor values land on 15 of the 62 data workers. Each job records the worker that ran it (the
worker's own index, from thread-local storage set at thread start)."""
from pathlib import Path
import subprocess, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/read.c').read_text()

def fn(p):
    a = s.index(p)
    return s[a:s.index('\n}', a) + 2]

def block(n):
    a = s.index('struct ' + n + ' {')
    return s[a:s.index('};', a) + 2]

a = s.index('#define GET_POOL_QDEPTH')
b = s.index('static void *get_pool_thread(', a)
pool = s[a:b] + '#define GET_MAP_WORKERS 2u\n'
thread = fn('static void *get_pool_thread(')
# the worker records its own index; nothing else of the thread changes
thread = thread.replace('    int si = (int)(intptr_t)arg;\n', '    int si = (int)(intptr_t)arg;\n    tls_worker = si;\n', 1)
assert 'tls_worker = si;' in thread

code = r'''
#include "client_internal.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static __thread uint64_t deadline;
static __thread int tls_worker = -1;
static unsigned char used[128];
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
int efs_client_rpc_past_deadline(void){return 0;}
static uint64_t get_budget_deadline(void){return 0;}
static uint32_t data_chunk_size(void){return 131072;}
void efs_buf_free(void*p,uint32_t n){(void)n;free(p);}
int efs_net_remaining_ms(int cap){return cap;}
int efs_client_pull_chunks_range(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;return 0;}
''' + block('get_batch') + block('read_miss') + block('chunk_get_job') + r'''
static void *chunk_get_worker(void *arg){struct chunk_get_job*j=arg;assert(tls_worker>=0&&tls_worker<128);__atomic_store_n(&used[tls_worker],1,__ATOMIC_RELAXED);j->rc=EFS_OK;return NULL;}
static void *get_job_run(void *arg){return chunk_get_worker(arg);}
''' + pool + thread + fn('static int get_wait_budget(')+fn('static int get_pool_shard(int map, unsigned k)') + fn('static int get_pool_ensure(void)') + fn('void efs_client_read_pools_stop(void)') + fn('static int get_pool_run_budgeted(') + fn('static int get_pool_run(') + r'''
static unsigned distinct(void){unsigned n=0;for(int i=0;i<128;i++)n+=used[i];return n;}
int main(void){
    assert(!get_pool_ensure());
    unsigned data = (unsigned)g_get_pool.nworkers - GET_MAP_WORKERS;
    struct chunk_get_job jobs[8];
    for (int b = 0; b < 8; b++) {
        memset(jobs, 0, sizeof jobs);
        for (int i = 0; i < 8; i++) jobs[i].rc = EFS_ERR_IO;
        assert(!get_pool_run(jobs, 8));
        for (int i = 0; i < 8; i++) assert(jobs[i].rc == EFS_OK);
    }
    unsigned d = distinct();
    printf("K604: 8 batches of 8 chunk fetches ran on %u distinct workers of %u data workers\n", d, data);
    efs_client_read_pools_stop();
    /* spread: the 64 fetches use every data worker (62; two workers take mapping jobs only); the base gives 15 */
    if (d < data) { printf("K604 FAIL: batches overlap on the same workers and leave others idle\n"); return 1; }
    printf("K604 PASS\n");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k604-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))], check=True)
    r = subprocess.run([str(p.with_suffix(''))], timeout=30)
    raise SystemExit(r.returncode)
