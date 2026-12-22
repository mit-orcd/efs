#!/usr/bin/env python3
"""K420: peer_conn_get with a peer in down-cooldown and one idle open connection.

Sliced unit: the function under test and its helpers are cut from src/server/peer_pool.c
and compiled with stubs for the network layer. Cases A-E; A is the red-before on devel
(cooldown refused a cached connection). Run: python3 tests/test_k420_pool_cooldown.py
"""
import os, subprocess, sys, tempfile

from sanitize_env import cflags, wrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "server", "peer_pool.c")
src = open(SRC).read()
import re

def block(start, end_marker="\n}\n"):
    a = src.index(start); b = src.index(end_marker, a) + len(end_marker)
    return src[a:b]
defs = src[src.index("#define EFS_PEER_DATA_CONNS"):src.index("enum { PEER_DATA")] + "\n#define EFS_PEER_DOWN_FAILS 3\n#define EFS_PEER_DOWN_MS 10000\n"
enum = block("enum { PEER_DATA", "};\n")
slot = block("struct peer_slot {", "};\n")
cls = block("static int peer_class_of(int s)")
now = block("static uint64_t peer_now_ms(void)")
get = block("static struct efs_conn *peer_conn_get(")
out = f'''#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#include <stdlib.h>
#include <errno.h>
#define EFS_CONNECT_TIMEOUT_SEC 2
{defs}
struct efs_conn {{ int64_t last_ok_ms; int id; }};
struct server_peer_arm {{ int *cut; }};
{enum}
{slot}
{cls}
{now}
static int g_stopping;
static int g_peer_closed_knob;
static int g_dials;
static struct peer_slot g_slot;
static struct peer_slot *peer_slot_for(const char *host, uint16_t port) {{ (void)host; (void)port; return &g_slot; }}
static void peer_reap_idle_locked(struct peer_slot *p, uint64_t now) {{ (void)p; (void)now; }}
static struct efs_conn *peer_connect(const char *h, uint16_t pt, const struct server_peer_arm *ar)
{{ (void)h; (void)pt; (void)ar; g_dials++; return NULL; }}
static int efs_conn_peer_closed(struct efs_conn *c) {{ (void)c; return g_peer_closed_knob; }}
static void efs_conn_destroy(struct efs_conn *c) {{ (void)c; }}
static uint64_t efs_net_deadline_ms(void) {{ return 0; }}
static void efs_net_set_deadline_ms(uint64_t d) {{ (void)d; }}
static int efs_net_remaining_ms(int cap) {{ return cap; }}
{get}
static int fails;
#define CHECK(c, msg) do {{ if (!(c)) {{ printf("FAIL %s\\n", msg); fails++; }} else printf("ok   %s\\n", msg); }} while (0)
static void reset(void) {{
    memset(&g_slot, 0, sizeof g_slot);
    pthread_mutex_init(&g_slot.lock, NULL);
    for (int i = 0; i < PEER_CLASSES; i++) pthread_cond_init(&g_slot.cv[i], NULL);
    g_peer_closed_knob = 0; g_dials = 0; g_stopping = 0;
}}
int main(void) {{
    struct efs_conn c1 = {{ 0, 1 }}, c2 = {{ 0, 2 }};
    uint64_t now = peer_now_ms();
    /* A: cooldown on, one idle open connection: must be returned (K420). */
    reset(); g_slot.down_until_ms = now + 10000; g_slot.fail_streak = 3;
    c1.last_ok_ms = (int64_t)now; g_slot.conn[0] = &c1;
    struct efs_conn *r = peer_conn_get("10.0.0.2", 7000, PEER_DATA, NULL);
    CHECK(r == &c1 && g_dials == 0, "A cooldown + idle open conn returns it, no dial");
    /* B: cooldown on, no connection: refused, and no dial (dial storms stop). */
    reset(); g_slot.down_until_ms = now + 10000; g_slot.fail_streak = 3;
    r = peer_conn_get("10.0.0.2", 7000, PEER_DATA, NULL);
    CHECK(r == NULL && g_dials == 0, "B cooldown + no conn refuses, no dial");
    /* C: cooldown on, cached connection dead (peer closed): dropped fast, no dial, refused. */
    reset(); g_slot.down_until_ms = now + 10000; g_slot.fail_streak = 3;
    c2.last_ok_ms = 0; g_slot.conn[0] = &c2; g_peer_closed_knob = 1;
    r = peer_conn_get("10.0.0.2", 7000, PEER_DATA, NULL);
    CHECK(r == NULL && g_dials == 0 && g_slot.conn[0] == NULL, "C cooldown + dead cached conn: dropped, refused, no dial");
    /* D: no cooldown, cached connection: returned (baseline). */
    reset(); c1.last_ok_ms = (int64_t)now; g_slot.conn[0] = &c1;
    r = peer_conn_get("10.0.0.2", 7000, PEER_DATA, NULL);
    CHECK(r == &c1 && g_dials == 0, "D no cooldown + cached conn returns it");
    /* E: no cooldown, no connection: dials once (baseline). */
    reset();
    r = peer_conn_get("10.0.0.2", 7000, PEER_DATA, NULL);
    CHECK(r == NULL && g_dials == 1, "E no cooldown + no conn dials");
    printf("%s (%d failing)\\n", fails ? "RED" : "GREEN", fails);
    return fails ? 1 : 0;
}}
'''


def main():
    with tempfile.TemporaryDirectory(prefix="k420-") as d:
        c = os.path.join(d, "unit.c")
        exe = os.path.join(d, "unit")
        with open(c, "w") as f:
            f.write(out)
        subprocess.check_call([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wno-unused-function"] + cflags() +
                              ["-o", exe, c, "-lpthread"])
        sys.exit(subprocess.call(wrap() + [exe]))

if __name__ == "__main__":
    main()
