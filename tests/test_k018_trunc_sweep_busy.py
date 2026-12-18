#!/usr/bin/env python3
"""K018 (Codex 593): a BUSY refusal of a TRUNC_SWEEP proposal must not count as an ack error.

host_gc_propose exempts BUSY from its error counters for the sweep commands the truncate pass re-proposes
(REQ_SWEEP_NEXT, LANE_SWEEP_MULTI, CLOSE_STEP, PUT_TICKET_DRAIN). TRUNC_SWEEP is proposed by host_gc_trunc_pass
on every GC pass until its lane stamp advances, so a BUSY on it is retried, not lost: it must be exempt too.
The test drives the extracted host_gc_propose with a proposal that returns BUSY and asserts gc_ack_errors stays 0.
Red on a head without the exemption; green with it.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc

root = Path(__file__).resolve().parents[1]
text = csrc.module('raft_host')


def function(name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', text, re.M)
    if not m:
        raise RuntimeError(name)
    return text[m.start():text.index('\n}', m.end()) + 2]


source = r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
struct efs_raft {int leader;};
struct server {uint64_t gc_sweep_errors, gc_reap_errors, gc_ack_errors;};
struct efs_raft_host {int gc_running; pthread_mutex_t mu; struct server *s;};
static int bg_verdict;
static int host_bg_propose(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n, int verdict)
{ (void)h; (void)g; (void)c; (void)n; (void)verdict; return bg_verdict; }
''' + function('host_gc_propose') + r'''
int main(void)
{
    struct server s = {0};
    struct efs_raft_host h = {.gc_running = 1, .mu = PTHREAD_MUTEX_INITIALIZER, .s = &s};
    uint8_t cmd[64] = {EFS_MD_CMD_TRUNC_SWEEP};
    bg_verdict = EFS_ERR_BUSY;
    assert(host_gc_propose(&h, 0, cmd, 54) == EFS_ERR_BUSY);
    printf("BUSY TRUNC_SWEEP: gc_ack_errors=%llu gc_sweep_errors=%llu\n",
           (unsigned long long)s.gc_ack_errors, (unsigned long long)s.gc_sweep_errors);
    assert(s.gc_ack_errors == 0);
    puts("K018 trunc sweep busy: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k018-trunc-busy-') as d:
    path = Path(d) / 'test.c'
    path.write_text(source)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                   *shlex.split(os.environ.get('EFS_TEST_CFLAGS', '')), '-I' + str(root / 'include'), str(path),
                   '-o', str(path.with_suffix(''))], check=True)
    subprocess.run([str(path.with_suffix(''))], check=True)
