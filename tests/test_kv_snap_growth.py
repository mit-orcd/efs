#!/usr/bin/env python3
"""H1: exercise the whole-image collector's real capacity helper without large allocations."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, wrap

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'src/kv/kv_snap.c').read_text()
start = source.index('static int col_grow_a(')
end = source.index('\nstatic int col_cb(', start)
helper = source[start:end]
start = source.index('struct collect {')
collect = source[start:source.index('\n};', start) + 3]

code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include "efs/common.h"
''' + collect + r'''
static unsigned calls;
static size_t requested;
static int fail_alloc;
static uint8_t storage[16384];
static void *test_realloc(void *old, size_t size)
{
    assert(old == NULL || old == storage);
    calls++;
    requested = size;
    assert(size <= sizeof(storage));
    return fail_alloc ? NULL : storage;
}
#define realloc test_realloc
''' + helper + r'''
int main(void)
{
    struct collect c = {0};
    assert(col_grow_a(&c, 1) == EFS_OK);
    assert(c.acap == 4096 && c.arena == storage && calls == 1 && requested == 4096);
    c.alen = 4096;
    assert(col_grow_a(&c, 1) == EFS_OK);
    assert(c.acap == 8192 && calls == 2 && requested == 8192);
    assert(col_grow_a(&c, 0) == EFS_OK && calls == 2);
    c.alen = 8192;
    fail_alloc = 1;
    assert(col_grow_a(&c, 1) == EFS_ERR_NOMEM);
    assert(c.acap == 8192 && c.arena == storage && calls == 3 && requested == 16384);
    c.alen = c.acap = UINT32_C(0x80000000);
    calls = 0;
    assert(col_grow_a(&c, 1) == EFS_ERR_NOMEM);
    assert(c.acap == UINT32_C(0x80000000) && c.arena == storage && calls == 0);
    /* Reach the same boundary after several valid doublings. */
    c.acap = 4096;
    assert(col_grow_a(&c, 1) == EFS_ERR_NOMEM && calls == 0 && c.acap == 4096);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-kv-snap-growth-') as directory:
    path = Path(directory)
    fixture = path / 'growth.c'
    exe = path / 'growth'
    fixture.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=c11', '-O0', '-g', '-Wall', '-Wextra', '-Werror',
        '-I', str(ROOT / 'include'), str(fixture), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=0.5)
print('PASS: snapshot collector growth, allocation failure and overflow refusal')
