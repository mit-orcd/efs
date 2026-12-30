#!/usr/bin/env python3
"""K507: an import that was already running when the store was found damaged finishes; the halt must stand.
host_store_damaged and the end-of-import block are taken from the production source. An image that covers a command halt still clears it."""
import os
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
s = open(os.path.join(ROOT, 'src/server/raft_host.c')).read()
a = s.index('        /* W130/K6: an image that covers the halt point')
block = s[a:s.index('        pthread_mutex_unlock(&h->snap_mu);', a)]
b = s.index('static void host_store_damaged(struct host_group *g, int why)\n{')
damaged = s[b:s.index('\n}\n', b) + 3]
h = s.index('static void host_set_halt(struct host_group *g, int why)\n{')
damaged = s[h:s.index('\n}\n', h) + 3] + damaged
harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define EFS_ERR_IO (-1)
#define EFS_ERR_STORE (-38)
#define efs_telemetry_log(level, ...) printf(__VA_ARGS__)
struct host_group { int incompatible, damaged_row, halt_txn; unsigned group, damaged_key_len; void *host;
                    uint64_t import_incl, incompat_index; int mode_refused; };
static void host_pump_kick(void *h) { (void)h; }
''' + damaged + r'''
static void finish(struct host_group *g)
{
''' + block + r'''
}
int main(void)
{
    /* an import is running (incl 90) when a read outside apply fails; it ends before or after the pump's mark */
    struct host_group early = {.import_incl = 90}, bad = {.import_incl = 90}, cmd = {1, 2, -5, 1, 0, 0, 90, 7, 0};
    /* Even a covering image must leave a metadata-mode refusal in place. */
    struct host_group refused = cmd;
    refused.mode_refused = 1;
    finish(&refused);
    assert(refused.incompatible && refused.damaged_row == 2 && refused.halt_txn == -5);
    host_store_damaged(&early, EFS_ERR_STORE);
    finish(&early);
    assert(early.halt_txn == EFS_ERR_STORE && early.damaged_row == 2);
    host_store_damaged(&bad, EFS_ERR_STORE);
    bad.incompatible = 1, bad.incompat_index = 7; /* the pump */
    finish(&bad);
    assert(bad.incompatible == 1 && bad.damaged_row == 2 && bad.halt_txn == EFS_ERR_STORE);
    finish(&cmd);
    assert(!cmd.incompatible && !cmd.damaged_row && !cmd.halt_txn);
    puts("K507-import-halt PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    c, exe = os.path.join(d, 't.c'), os.path.join(d, 't')
    open(c, 'w').write(harness)
    subprocess.run([os.environ.get('CC', 'cc'), *cflags(), '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-g', c, '-o', exe], check=True)
    subprocess.run([exe], check=True)
