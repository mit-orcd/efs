#!/usr/bin/env python3
"""K236 (D53): no shared-mode write() runs unlisted. With all cells of the table taken, the next call waits for
one; it is listed before it returns. The table runs from its production source."""
from pathlib import Path
import subprocess
import tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/write.c').read_text()
a = s.index('#define SHARED_CALLS ')
table = s[a:s.index('\n}\n', s.index('void efs_dcache_shared_write_end(int cell)', a)) + 3]
code = r"""
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <unistd.h>
typedef uint64_t efs_ino_t;
static struct { pthread_mutex_t dirty_mu; } g_client = { PTHREAD_MUTEX_INITIALIZER };
""" + table + r"""
static int got = -2;
static void *late(void *arg)
{
    int cell = efs_dcache_shared_write_begin(99);
    pthread_mutex_lock(&g_client.dirty_mu);
    assert(cell >= 0 && g_shared_call[cell] == 99 && shared_call_locked(99));
    got = cell;
    pthread_mutex_unlock(&g_client.dirty_mu);
    efs_dcache_shared_write_end(cell);
    return arg;
}
int main(void)
{
    for (int i = 0; i < SHARED_CALLS; i++)
        assert(efs_dcache_shared_write_begin(1000 + i) == i);
    pthread_t t;
    assert(!pthread_create(&t, 0, late, 0));
    usleep(200000); /* the test's own wait: long enough for an unlisted return to show */
    pthread_mutex_lock(&g_client.dirty_mu);
    assert(got == -2 && !shared_call_locked(99));
    pthread_mutex_unlock(&g_client.dirty_mu);
    efs_dcache_shared_write_end(5);
    assert(!pthread_join(t, 0) && got == 5);
    pthread_mutex_lock(&g_client.dirty_mu);
    assert(!shared_call_locked(99) && !shared_call_locked(1005) && shared_call_locked(1006));
    pthread_mutex_unlock(&g_client.dirty_mu);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(code)
    subprocess.run(['cc', '-Wall', '-Werror', *cflags(), '-pthread', str(src), '-o', d + '/t'], check=True)
    subprocess.run(wrap() + [d + '/t'], check=True)
print('k236 shared call table: PASS')
