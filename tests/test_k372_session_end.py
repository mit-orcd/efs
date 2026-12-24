#!/usr/bin/env python3
"""K372 ruling, unmount: efs_client_session_end must not report clean while the revoke did not run to completion.

The latch (g_client.session_fenced) is set by any single shard's FENCED reply. It does not prove every touched shard
was fenced, so the session end must still run the revoke when the latch is set. The real function is sliced from
src/client/inode_rpc.c and driven with a stubbed revoke whose outcome the case chooses.
"""
import os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "client", "inode_rpc.c")

PRELUDE = r"""
#include "efs/protocol.h"
#include "efs/session.h"
#include "efs/session_revoke.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdlib.h>
static struct { int session_started; int session_fenced; } g_client;
static int revoke_calls, revoke_rc;
static uint64_t deadline_ms;
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline_ms; }
static void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline_ms = d; }
static void efs_buf_pressure_progress(void) {}
static void efs_degraded_totals_report(FILE *f) { (void)f; }
/* K465: and the count of requests that outlasted a budget (progress.c). */
#define EFS_WAIT_B_MS 30000
static uint64_t efs_request_long_count(void) { return 0; }
static int efs_client_publication_id(uint64_t seq, struct efs_opid *out) { (void)seq; memset(out, 0, sizeof(*out)); return EFS_OK; }
static int session_revoke_submit(void *ctx, const uint8_t *p, uint32_t n, struct efs_msg_raft_mkfs_reply *o) { (void)ctx; (void)p; (void)n; (void)o; return EFS_OK; }
static int session_revoke_submit_noted(void *ctx, const uint8_t *p, uint32_t n, struct efs_msg_raft_mkfs_reply *o) { return session_revoke_submit(ctx, p, n, o); }
static int g_session_ending;
static void session_revoke_progress(void *ctx, const char *stage, uint32_t done, uint32_t total) { (void)ctx; (void)stage; (void)done; (void)total; }
void efs_session_revoke_report(FILE *f, const char *p, const uint8_t u[16], const struct efs_session_revoke_result *r) { (void)f; (void)p; (void)u; (void)r; }
int efs_client_session_fenced(void) { return __atomic_load_n(&g_client.session_fenced, __ATOMIC_ACQUIRE); }
#define EFS_CLIENT_REVOKE_PARALLEL 16u
/* the revoke: one stub outcome per case. An unreachable touched shard ends it with an error, as the fence stage does. */
int efs_session_revoke(const struct efs_session_rpc *rpc, const uint8_t uuid[EFS_OPID_UUID_LEN], struct efs_session_revoke_result *res) {
 (void)rpc; (void)uuid;
 revoke_calls++;
 memset(res, 0, sizeof(*res));
 res->phase = revoke_rc ? "fence" : "finish";
 res->ntouch = 2;
 res->reason = "";
 res->waited = "";
 return revoke_rc;
}
static char g_session_end_reason[320];
"""

MAIN = r"""
int main(void) {
 /* A: a FENCED reply from one shard latched the session; the revoke cannot reach a touched shard */
 g_client.session_started = 1; g_client.session_fenced = 1; revoke_rc = EFS_ERR_BUSY; revoke_calls = 0;
 int rc = efs_client_session_end();
 assert(revoke_calls == 1 && "latched session: the revoke must still run");
 assert(rc != EFS_OK && "latched session, unreachable shard: the unmount must not report clean");
 /* (a): the unclean reason names the operator's fence and the session uuid (zero in this stub) */
 assert(strstr(g_session_end_reason, "efs-mgmt raft-session NODE:PORT fence 00000000000000000000000000000000") != NULL);
 assert(strstr(g_session_end_reason, "the name may appear until the operator fences") != NULL);
 /* B: latched, and the revoke completes: clean */
 g_client.session_fenced = 1; revoke_rc = EFS_OK; revoke_calls = 0;
 rc = efs_client_session_end();
 assert(revoke_calls == 1 && rc == EFS_OK);
 /* C: not latched, unreachable: not clean */
 g_client.session_fenced = 0; revoke_rc = EFS_ERR_BUSY; revoke_calls = 0;
 rc = efs_client_session_end();
 assert(revoke_calls == 1 && rc != EFS_OK);
 /* D: no session started: nothing to revoke, clean */
 g_client.session_started = 0; g_client.session_fenced = 0; revoke_calls = 0;
 assert(efs_client_session_end() == EFS_OK && revoke_calls == 0);
 puts("K372 unmount session end: a latched session is still revoked; an unreachable shard is not clean PASS");
 return 0;
}
"""


def slice_text(text, header):
    i = text.index(header)
    depth, seen = 0, False
    for j in range(i, len(text)):
        c = text[j]
        if c == "{":
            depth += 1
            seen = True
        elif c == "}":
            depth -= 1
            if seen and depth == 0:
                return text[i:j + 1]
    raise SystemExit("slice: unbalanced braces for " + header)


def main():
    with open(SRC, encoding="utf-8") as f:
        text = f.read()
    end = slice_text(text, "int efs_client_session_end(void)")
    src = PRELUDE + "\n" + end + "\n" + MAIN
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "session_end.c")
        exe = os.path.join(d, "session_end")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["cc", "-std=gnu11", "-D_GNU_SOURCE", "-Wall", "-Werror", "-Wno-unused-function",
                        "-I", os.path.join(ROOT, "include"), "-I", os.path.join(ROOT, "src", "common"),
                        "-o", exe, c], check=True)
        return subprocess.run([exe]).returncode


if __name__ == "__main__":
    sys.exit(main())
