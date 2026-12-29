#!/usr/bin/env python3
"""K653: the leader's silent-voter log names a member only for what it failed to answer.

Compiles host_silent_log() (src/server/raft_host.c) from the source with stubs, as tests/test_k475_silent.py does:
no daemons. Two cases:
 1. a member logged silent, then the leader begins to send it an image and it answers nothing: no "answers again";
 2. a member that answered every piece of its image, just installed (image replies do not renew ack_age, so the
    answer age is old right after the install): no "is silent".
Usage: python3 tests/test_k653_silent_image.py"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sanitize_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HOST = (ROOT / 'src/server/raft_host.c').read_text()


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


C = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include "efs/telemetry.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#define HOST_NGROUPS 2
#define HOST_ELECT_BASE 100
#ifndef __linux__
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *fmt, ...) 
{ va_list ap; va_start(ap, fmt); (void)critical; vfprintf(stderr, fmt, ap); va_end(ap); }
#endif
''' + section(HOST, '#define HOST_UNRESPONSIVE_TICKS', '/* K367:') + r'''
static uint64_t ack[8], age[8], img[8], lead_age; static uint32_t voters_ = 7; static int role = EFS_RAFT_LEADER;
struct efs_raft { int x; };
static int stub_role(const struct efs_raft *r) { (void)r; return role; }
static uint32_t stub_voters(const struct efs_raft *r) { (void)r; return voters_; }
static int stub_progress(const struct efs_raft *r, int p, struct efs_raft_peer_progress *pp)
{ (void)r; memset(pp, 0, sizeof(*pp)); pp->ack_age = ack[p]; pp->match_age = age[p]; pp->image = img[p];
  pp->lead_age = lead_age; return EFS_OK; }
#define efs_raft_role(r) stub_role(r)
#define efs_raft_voters(r) stub_voters(r)
#define efs_raft_peer_progress(r, p, pp) stub_progress(r, p, pp)
struct efs_raft_host { int running; pthread_mutex_t mu; int raft_id; uint32_t silent_logged[HOST_NGROUPS], stuck_logged[HOST_NGROUPS]; struct { struct efs_raft *r; uint8_t group; } g[HOST_NGROUPS]; };
''' + section(HOST, '/* K475: one line when a voter', 'static void *host_pump(') + r'''
#define OLD 500
#define YOUNG 6
int main(void)
{
    struct efs_raft raft; struct efs_raft_host host = { .raft_id = 0, .g = { { &raft, 0 }, { &raft, 2 } } };
    lead_age = 1000;
    /* Case 1: node 2 stopped. Silent, then the leader starts an image to it; it answers nothing. */
    for (int p = 0; p < 8; p++) { ack[p] = YOUNG; age[p] = UINT64_MAX; img[p] = 0; }
    ack[1] = OLD;
    host_silent_log(&host, 0);
    assert(host.silent_logged[0] == 2);
    img[1] = 2; age[1] = 0; /* the image starts: its offset is new progress, the member answered nothing */
    host_silent_log(&host, 0);
    if (!(host.silent_logged[0] & 2)) {
        fprintf(stderr, "K653 case 1: node 2 logged \"answers again\" when its image began, with no answer\n");
        return 1;
    }
    age[1] = OLD; /* the image stands still */
    host_silent_log(&host, 0);
    assert(host.silent_logged[0] & 2);
    /* Case 2: node 3 takes an image and answers every piece; right after the install image is 0 and ack_age old. */
    struct efs_raft_host h2 = { .raft_id = 0, .g = { { &raft, 0 }, { &raft, 2 } } };
    for (int p = 0; p < 8; p++) { ack[p] = YOUNG; age[p] = UINT64_MAX; img[p] = 0; }
    img[2] = 2; age[2] = 1; ack[2] = OLD; /* pieces answered, but image replies do not renew ack_age */
    host_silent_log(&h2, 0);
    assert(!(h2.silent_logged[0] & 4));
    img[2] = 0; age[2] = UINT64_MAX; /* installed */
    host_silent_log(&h2, 0);
    if (h2.silent_logged[0] & 4) {
        fprintf(stderr, "K653 case 2: node 3 logged \"is silent\" right after its image was installed\n");
        return 1;
    }
    puts("K653 silent-voter log around an image: PASS");
    return 0;
}
'''

with tempfile.TemporaryDirectory() as d:
    c = Path(d) / 't.c'
    c.write_text(C)
    exe = str(Path(d) / 't')
    subprocess.run(['cc', '-std=c11', '-Wall', '-D_GNU_SOURCE', '-I', str(ROOT / 'include'), *sanitize_env.cflags(),
                    str(c), *([str(ROOT / 'src/common/telemetry.c'), str(ROOT / 'src/common/log_ts.c'), '-lpthread']
                              if sys.platform.startswith('linux') else []), '-o', exe], check=True)
    out = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    sys.stdout.write(out.stdout)
    sys.stderr.write(out.stderr)
    sys.exit(out.returncode)
