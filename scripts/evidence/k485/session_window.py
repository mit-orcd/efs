#!/usr/bin/env python3
"""K485 recall case (c): the check a cached read() makes of a session the operator has terminated (K129).

Production efs_client_session_usable(): the server's view says terminated; the mount proved its session 1 s ago.
Red (exit 1): the check answers OK, so read() is served from the cache until the proof is EFS_IO_TIMEOUT_MS old.
Not part of make test."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
src = (root / 'src/client/inode_rpc.c').read_text()
a = src.index('int efs_client_session_usable(void)\n{')
body = src[a:src.index('\n}', a) + 3]
program = r'''
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include "efs/common.h"
#include "efs/protocol.h"
#define EFS_SESSION_ACTIVE_ 0
static uint64_t session_proof_ms, asked;
static int efs_client_session_fenced(void) { return 0; }
static void efs_client_session_fence(int rc) { (void)rc; }
static int efs_client_publication_id(int n, struct efs_opid *id) { (void)n; id->session_epoch = 1; return EFS_OK; }
static int session_owner_view(struct efs_opid *id, uint32_t s, uint64_t *v)
{ (void)id; (void)s; asked++; *v = 1; return EFS_ERR_NOT_FOUND; } /* terminated */
static uint32_t efs_kv_session_shard(const uint8_t *u) { (void)u; return 0; }
''' + body + r'''
int main(void) {
    struct timespec ts;
    clock_gettime(CLOCK_BOOTTIME, &ts);
    session_proof_ms = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000 - 1000;
    int rc = efs_client_session_usable();
    printf("terminated session, proof 1 s old: rc=%d server asked %llu times\n", rc, (unsigned long long)asked);
    return rc == EFS_OK;
}
'''
program = program.replace('#include <time.h>', '#include <time.h>\n#ifndef CLOCK_BOOTTIME\n#define CLOCK_BOOTTIME CLOCK_MONOTONIC\n#endif\n#include "efs/session.h"' if (root / 'include/efs/session.h').exists() else '#include <time.h>\n#ifndef CLOCK_BOOTTIME\n#define CLOCK_BOOTTIME CLOCK_MONOTONIC\n#endif')
with tempfile.TemporaryDirectory(prefix='efs-k485s-') as d:
    c, exe = Path(d) / 't.c', Path(d) / 't'
    c.write_text(program)
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(c), '-o', str(exe)], check=True)
    sys.exit(subprocess.run([str(exe)]).returncode)
