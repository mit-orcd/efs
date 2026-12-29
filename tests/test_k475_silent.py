#!/usr/bin/env python3
"""K475: a voter its leader has not heard from is named, in one group or both, and never judged as fine by a
member that cannot know; the leader logs one line per change of state.

Compiles status_voter_states() (src/mgmt/efs_mgmt.c) and host_silent_log() (src/server/raft_host.c) from the
sources with stubs: no daemons. K475: on Linux, host_silent_log() runs once more with stderr a full unread pipe
and the real log reporter bound: it runs on host_pump under h->mu, so it must not wait for the pipe. Usage: python3 tests/test_k475_silent.py"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sanitize_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MGMT = (ROOT / 'src/mgmt/efs_mgmt.c').read_text()
HOST = (ROOT / 'src/server/raft_host.c').read_text()


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


C = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include "efs/telemetry.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#define HOST_NGROUPS 2
#define HOST_ELECT_BASE 100
#ifndef __linux__ /* src/common/log_ts.c is Linux only: the line goes straight to stderr */
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *fmt, ...)
{ va_list ap; va_start(ap, fmt); (void)critical; vfprintf(stderr, fmt, ap); va_end(ap); }
#endif
''' + section(HOST, '#define HOST_UNRESPONSIVE_TICKS', '/* K367:') + r'''
static uint64_t ack[8], age[8], img[8], lead_age; static uint32_t voters_ = 7; static int role = EFS_RAFT_LEADER;
struct efs_raft { int x; };
static int stub_role(const struct efs_raft *r) { (void)r; return role; }
static uint32_t stub_voters(const struct efs_raft *r) { (void)r; return voters_; }
#define group_raft(hh, gr) ((hh)->g[0].r)
static int stub_progress(const struct efs_raft *r, int p, struct efs_raft_peer_progress *pp)
{ (void)r; memset(pp, 0, sizeof(*pp)); pp->ack_age = ack[p]; pp->match_age = age[p]; pp->image = img[p];
  pp->lead_age = lead_age; return EFS_OK; }
#define efs_raft_role(r) stub_role(r)
#define efs_raft_voters(r) stub_voters(r)
#define efs_raft_peer_progress(r, p, pp) stub_progress(r, p, pp)
#include <pthread.h>
struct efs_raft_host { int running; pthread_mutex_t mu; int raft_id; uint32_t silent_logged[HOST_NGROUPS], stuck_logged[HOST_NGROUPS]; struct { struct efs_raft *r; uint8_t group; } g[HOST_NGROUPS]; };
''' + section(HOST, '/* K475: one line when a voter', 'static void *host_pump(') + r'''
struct efs_raft_host *g_host;
''' + section(HOST, 'uint32_t server_raft_host_unresponsive_voters(', '/* Commit index of a group') + section(MGMT, '/* K475: the voters each', '/* A9/D42:') + r'''
/* both of status's halted lines, sliced from the source */
static void print_halted(uint8_t why)
{
    struct efs_msg_raft_status_reply one = { .ngroups = 1 }, *r = &one;
    struct { unsigned id; } nodes[1] = { { 2 } };
    unsigned i = 0;
    one.groups[0].group = 2;
    one.groups[0].halted = why;
    {
        struct efs_raft_group_status *g = &one.groups[0];
''' + section(MGMT, '        if (g->halted)\n            printf', '        /* W145: replication progress') + r'''
    }
    for (uint32_t g = 0; g < 1; g++)
''' + section(MGMT, '            if (r->groups[g].halted)\n', '        if (r->kv_read_pass)') + r'''
}
static struct efs_msg_raft_status_reply r[3];
static struct status_health h;
/* Three members; node 1 leads both groups at term 4; everyone has answered and lacks nothing. */
static void base(void)
{
    memset(r, 0, sizeof(r));
    for (int n = 0; n < 3; n++) {
        r[n].node_id = (uint32_t)n + 1; r[n].ngroups = 2;
        for (int g = 0; g < 2; g++) {
            struct efs_raft_group_status *gs = &r[n].groups[g];
            gs->group = (uint8_t)(g * 2); gs->hosted = 1; gs->term = 4; gs->voters = 7; gs->npeers = 3;
            gs->role = n == 0 ? EFS_RAFT_LEADER : 0; gs->log_floor = 100;
            for (int p = 0; p < 3; p++) {
                gs->peers[p].ack_age = p ? 6 : UINT64_MAX; gs->peers[p].match_age = UINT64_MAX;
                gs->peers[p].match_index = 500;
            }
        }
    }
}
#define P(g, p) r[0].groups[g].peers[p]
#define LIM EFS_RAFT_SILENT_TICKS

#ifdef __linux__
/* The line is printed with stderr a full pipe nobody reads: host_silent_log must return (alarm: red), and the
 * line must come out once the pipe is read. */
static int full_pipe(void)
{
    struct efs_raft raft; struct efs_raft_host host = { .raft_id = 0, .g = { { &raft, 0 }, { &raft, 2 } } };
    for (int p = 0; p < 8; p++) { ack[p] = 6; age[p] = UINT64_MAX; }
    ack[1] = UINT64_MAX; lead_age = 1000;
    int fd[2]; static char all[1 << 20]; size_t got = 0;
    assert(!pipe(fd) && !fcntl(fd[1], F_SETFL, O_NONBLOCK));
    while (write(fd[1], "x", 1) == 1) { }
    assert(!fcntl(fd[1], F_SETFL, 0) && dup2(fd[1], 2) == 2);
    struct efs_telemetry *t = efs_telemetry_start(NULL);
    assert(t);
    alarm(5);
    host_silent_log(&host, 0);
    alarm(0);
    puts("full pipe: host_silent_log returned"); fflush(stdout);
    alarm(5); /* read until the queued line arrives */
    while (!strstr(all, "voter node 2 is silent")) {
        ssize_t n = read(fd[0], all + got, sizeof(all) - 1 - got);
        assert(n > 0); got += (size_t)n;
        for (size_t k = got - (size_t)n; k < got; k++) if (!all[k]) all[k] = ' ';
    }
    puts("full pipe: line delivered");
    return 0;
}
#endif

int main(int argc, char **argv)
{
    (void)argv;
#ifdef __linux__
    if (argc > 1) return full_pipe();
#endif
    (void)argc;
    for (uint8_t why = 1; why <= 3; why++)
        print_halted(why);
    base(); status_voter_states(r, 3, 0, &h);
    assert(h.ngroups == 2 && h.judged[0] && h.judged[1]);
    assert(!(h.silent[0] | h.stuck[0] | h.behind[0] | h.receiving[0] | h.pending[0]));
    /* silent: never (old leader) or stale, one group only */
    base(); P(0, 1).ack_age = UINT64_MAX; P(1, 2).ack_age = LIM; P(0, 2).ack_age = LIM - 1;
    status_voter_states(r, 3, 0, &h);
    assert(h.silent[0] == 2 && h.silent[1] == 4);
    /* never answered under a young leader: not yet known, not silent; one that answered is judged at once */
    base(); r[0].groups[0].young = 1; P(0, 1).ack_age = UINT64_MAX; P(0, 2).ack_age = LIM;
    status_voter_states(r, 3, 0, &h);
    assert(h.pending[0] == 2 && h.silent[0] == 4);
    /* a member that is down is DOWN only */
    base(); P(0, 1).ack_age = UINT64_MAX;
    status_voter_states(r, 3, 2, &h);
    assert(!h.silent[0]);
    /* not storing: answers, lacks entries, no progress */
    base(); P(0, 1).match_age = LIM; P(0, 2).match_age = LIM - 1;
    status_voter_states(r, 3, 0, &h);
    assert(h.stuck[0] == 2 && !h.silent[0]);
    /* needs an image; receiving one (whatever its ack age says) */
    base(); P(0, 1).image = 1; P(0, 1).match_age = LIM; P(1, 2).image = 2; P(1, 2).ack_age = LIM * 9;
    P(1, 2).match_age = 3;
    status_voter_states(r, 3, 0, &h);
    assert(h.behind[0] == 2 && !h.stuck[0] && h.receiving[1] == 4 && !h.silent[1] && !h.stuck[1]);
    assert(h.match[0][1] == 500 && h.floor[0] == 100);
    /* the highest term must say it leads; two claims at it cannot be judged */
    base(); r[1].groups[0].term = 5;
    status_voter_states(r, 3, 0, &h);
    assert(!h.judged[0] && h.judged[1]);
    base(); r[1].groups[0].role = EFS_RAFT_LEADER;
    status_voter_states(r, 3, 0, &h);
    assert(!h.judged[0]);
    /* nothing heard by any reply and no progress: silent, not a stalled image */
    base(); P(0, 1).image = 2; P(0, 1).match_age = LIM; P(0, 1).ack_age = LIM; P(0, 2).image = 3;
    P(0, 2).match_age = LIM; P(0, 2).ack_age = UINT64_MAX;
    status_voter_states(r, 3, 0, &h);
    assert(h.silent[0] == 6 && !h.stalled[0] && !h.import_stalled[0]);
    /* a transfer with no progress past the bound is stalled */
    base(); P(0, 1).image = 2; P(0, 1).match_age = LIM; P(0, 2).image = 2; P(0, 2).match_age = LIM - 1;
    status_voter_states(r, 3, 0, &h);
    assert(h.stalled[0] == 2 && h.receiving[0] == 4);
    /* sent and being imported: its own state; stalled only once the replies stop too */
    base(); P(0, 1).image = 3; P(0, 1).match_age = 3; P(0, 2).image = 3; P(0, 2).match_age = LIM;
    status_voter_states(r, 3, 0, &h);
    assert(h.importing[0] == 2 && h.import_stalled[0] == 4 && !h.stalled[0] && !h.receiving[0] && !h.silent[0] &&
           !h.stuck[0]);
    /* a full member never drops off the state line, and never hides a worse state */
    assert(!strcmp(status_state_line(0, 0, 0, 2), "FULL") && !status_full_note(0, 0, 0, 2)[0]);
    assert(!strcmp(status_state_line(0, 1, 0, 2), "DEGRADED") && !strcmp(status_full_note(0, 1, 0, 2), ", FULL"));
    assert(!strcmp(status_state_line(0, 0, 1, 2), "UNKNOWN") && !strcmp(status_full_note(0, 0, 1, 2), ", FULL"));
    assert(!strcmp(status_state_line(0, 0, 0, 1), "OK") && !status_full_note(0, 0, 0, 1)[0]);
    /* exit 1: down, a bad member, or voters that cannot be judged; not "not yet known" alone */
    base(); r[0].groups[0].young = 1; P(0, 1).ack_age = UINT64_MAX;
    status_voter_states(r, 3, 0, &h);
    assert(h.pending[0] == 2 && status_exit(0, &h) == 0);
    r[1].groups[0].term = 5; status_voter_states(r, 3, 0, &h);
    assert(status_exit(0, &h) == 1);
    base(); status_voter_states(r, 3, 0, &h);
    assert(status_exit(0, &h) == 0 && status_exit(1, &h) == 1);
    base(); P(0, 1).image = 3; P(0, 1).match_age = 3; status_voter_states(r, 3, 0, &h);
    assert(status_exit(0, &h) == 1);
    status_protection(0, &h, 1, 0, 0, 0, 0);

    /* K498's walk: a member's store gone for good, no write since, both counts 0: never "full" */
    base(); status_voter_states(r, 3, 2, &h);
    status_protection(2, &h, 1, 0, 0, 0, 0);
    /* silent instead of down: the same */
    base(); P(0, 2).ack_age = LIM; status_voter_states(r, 3, 0, &h);
    status_protection(0, &h, 1, 0, 0, 0, 0);
    /* down, and the counts not reported: still DEGRADED */
    base(); status_voter_states(r, 3, 2, &h);
    status_protection(2, &h, 0, 1, 0, 0, 0);
    /* back and caught up: full again */
    base(); status_voter_states(r, 3, 0, &h);
    status_protection(0, &h, 1, 0, 0, 0, 0);
    fflush(stdout);

    /* a higher-term leader wins over a stale one; a failed reply is ignored */
    base(); r[1].groups[0].role = EFS_RAFT_LEADER; r[1].groups[0].term = 5; P(0, 2).ack_age = UINT64_MAX;
    r[1].groups[0].peers[0].ack_age = 3;
    status_voter_states(r, 3, 0, &h);
    assert(h.judged[0] && !h.silent[0]);
    r[1].rc = -1;
    status_voter_states(r, 3, 0, &h);
    assert(h.silent[0] == 4);

    /* the leader's lines: one per change, none while the leadership is young or not the leader */
    struct efs_raft raft; struct efs_raft_host host = { .raft_id = 0, .g = { { &raft, 0 }, { &raft, 2 } } };
    for (int p = 0; p < 8; p++) { ack[p] = 6; age[p] = UINT64_MAX; }
    ack[1] = UINT64_MAX; lead_age = 10;
    host_silent_log(&host, 0); assert(!host.silent_logged[0]);
    lead_age = 1000;
    host_silent_log(&host, 0); host_silent_log(&host, 0); assert(host.silent_logged[0] == 2);
    ack[1] = 6; host_silent_log(&host, 0); host_silent_log(&host, 0); assert(!host.silent_logged[0]);
    age[2] = 500; host_silent_log(&host, 0); host_silent_log(&host, 0); assert(host.stuck_logged[0] == 4);
    age[2] = UINT64_MAX; host_silent_log(&host, 0); assert(!host.stuck_logged[0]);
    age[2] = 3; img[2] = 2; host_silent_log(&host, 0); assert(!host.stuck_logged[0]); /* a moving transfer */
    age[2] = 500; host_silent_log(&host, 0); assert(host.stuck_logged[0] == 4); /* a stalled one */
    img[2] = 0; host_silent_log(&host, 0); role = 0; host_silent_log(&host, 0);
    assert(!host.silent_logged[0] && !host.stuck_logged[0]);
    /* a voter removed while logged: its bits go with it, so its return logs from a clean state */
    role = EFS_RAFT_LEADER; lead_age = 1000; ack[1] = UINT64_MAX; age[2] = 500;
    host_silent_log(&host, 0); assert(host.silent_logged[0] == 2 && host.stuck_logged[0] == 4);
    voters_ = 1; host_silent_log(&host, 0); assert(!host.silent_logged[0] && !host.stuck_logged[0]);
    voters_ = 7; ack[1] = 6; age[2] = UINT64_MAX; host_silent_log(&host, 0); role = 0; host_silent_log(&host, 0);
    /* an importing voter is neither silent nor storing nothing */
    role = EFS_RAFT_LEADER; img[1] = 3; ack[1] = UINT64_MAX; age[1] = 3;
    host_silent_log(&host, 0); assert(!host.silent_logged[0] && !host.stuck_logged[0]);
    img[1] = 0; ack[1] = 6; age[1] = UINT64_MAX;
    /* a stalled transfer and a stalled import: each logged once under the words status prints, and once back */
    role = EFS_RAFT_LEADER;
    for (int k = 2; k <= 3; k++) {
        img[1] = k; age[1] = 500; ack[1] = 6;
        host_silent_log(&host, 0); host_silent_log(&host, 0); assert(host.stuck_logged[0] == 2);
        img[1] = 0; age[1] = UINT64_MAX; ack[1] = 6;
        host_silent_log(&host, 0); host_silent_log(&host, 0); assert(!host.stuck_logged[0]);
    }
    /* a dead member with an image pending is silent, not a stalled transfer */
    img[1] = 2; age[1] = 500; ack[1] = HOST_UNRESPONSIVE_TICKS;
    host_silent_log(&host, 0); assert(host.silent_logged[0] == 2 && !host.stuck_logged[0]);
    img[1] = 0; age[1] = UINT64_MAX; ack[1] = 6; host_silent_log(&host, 0); assert(!host.silent_logged[0]);
    /* the packer: a new leader's unheard voter is not quiet for one election timeout; a stale one is at once */
    role = EFS_RAFT_LEADER; host.running = 1; pthread_mutex_init(&host.mu, NULL); g_host = &host;
    for (int p = 0; p < 8; p++) ack[p] = 6;
    ack[1] = UINT64_MAX; lead_age = HOST_ELECT_BASE - 1;
    assert(server_raft_host_unresponsive_voters(0) == 0);
    lead_age = HOST_ELECT_BASE;
    assert(server_raft_host_unresponsive_voters(0) == 2);
    lead_age = 0; ack[1] = HOST_UNRESPONSIVE_TICKS;
    assert(server_raft_host_unresponsive_voters(0) == 2);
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
    out = subprocess.run([exe], capture_output=True, text=True)
    sys.stdout.write(out.stdout)
    assert out.returncode == 0, out.stderr
    rebuild = 'store failed, not leading, still voting; rebuild from a sound member: efsd --rebuild-kv'
    said = [f'damaged KV store; {rebuild}', 'entry or row it cannot apply', rebuild]
    halted = [l for l in out.stdout.splitlines() if 'halted' in l]
    assert halted == [x for w in said for x in (f'    halted: {w}', f'  node 2: BAD: group 2 halted: {w}')], halted
    prot = [l for l in out.stdout.splitlines() if l.startswith('Protection:')]
    tail = 'its copies are not checked and one more failure may lose access'
    counts = ' (0 chunks and 0 packed segments marked degraded)'
    assert prot == [f'Protection: DEGRADED: node 2 is not up, answering and storing; {tail}{counts}',  # importing
                    f'Protection: DEGRADED: node 2 is not up, answering and storing; {tail}{counts}',
                    f'Protection: DEGRADED: node 3 is not up, answering and storing; {tail}{counts}',
                    f'Protection: DEGRADED: node 2 is not up, answering and storing; {tail} (degraded counts not reported)',
                    'Protection: full (2+1: every chunk and packed segment tolerates one lost node)'], prot
    lines = [l for l in out.stderr.splitlines() if l.startswith('raft-host: group')]
    lines, removed = lines[:5], lines[5:]
    assert removed == ['raft-host: group 0: voter node 2 is silent (no answer for 2 s or more)',
                       'raft-host: group 0: voter node 3 stores nothing (no progress for 2 s or more)',
                       'raft-host: group 0: voter node 2: Receiving an image, stalled (no progress for 2 s or more)',
                       'raft-host: group 0: voter node 2 stores again',
                       'raft-host: group 0: voter node 2: Importing an image, stalled (no progress for 2 s or more)',
                       'raft-host: group 0: voter node 2 stores again',
                       'raft-host: group 0: voter node 2 is silent (no answer for 2 s or more)',
                       'raft-host: group 0: voter node 2 answers again'], removed
    assert lines == ['raft-host: group 0: voter node 2 is silent (no answer for 2 s or more)',
                     'raft-host: group 0: voter node 2 answers again',
                     'raft-host: group 0: voter node 3 stores nothing (no progress for 2 s or more)',
                     'raft-host: group 0: voter node 3 stores again',
                     'raft-host: group 0: voter node 3: Receiving an image, stalled (no progress for 2 s or more)'], lines
    if sys.platform.startswith('linux'):
        full = subprocess.run([exe, 'full-pipe'], capture_output=True, text=True, timeout=60)
        sys.stdout.write(full.stdout)
        assert full.returncode == 0, f'K475: host_silent_log waited for a full stderr pipe (rc {full.returncode})'
    print('K475 silent voters: PASS' + ('' if sys.platform.startswith('linux') else ' (full-pipe arm: NOTRUN, Linux only)'))
