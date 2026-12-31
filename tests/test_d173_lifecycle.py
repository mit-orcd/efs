"""Source boundaries for metadata-only lifecycle; live worker counts are separate."""
from pathlib import Path
import subprocess
from fixture_work import fixture_work
from sanitize_env import cflags
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MetadataLifecycle(unittest.TestCase):
    def test_stopped_membership(self):
        src = (ROOT / "src/server/member_store.c").read_text()
        start = src.index("static int stopped_anchors(")
        body = src[start:src.index("\n}", start) + 2]
        code = r'''
#include "member_store.h"
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static struct efs_membership original = {
    .count = 3, .formed = 3, .cluster = 37,
    .m = {{1, 24201, 11, "a"}, {2, 24202, 12, "b"}, {3, 24203, 13, "c"}}};
static int absent, different, unreadable;
#define ms_err snprintf
#define read_small(p,b,n,l) (*(l) = snprintf((char *)(b), n, "exit\noutcome=orderly\nmetadata_persist=done\n"), 0)
#define efs_kv_lsm_inspect(p) ((struct efs_kv *)&original)
#define efs_kv_lsm_close(k) ((void)(k))
int efs_kv_key_membership(uint32_t shard, uint8_t *key, uint32_t *len) {
    *key = shard; *len = 1; return EFS_OK;
}
static int get_row(uint8_t anchor, uint8_t *out, uint32_t *len) {
    if (absent & anchor) return EFS_ERR_NOT_FOUND;
    if (unreadable == anchor) return EFS_ERR_IO;
    struct efs_membership m = original;
    if (different == anchor) ++m.cluster;
    size_t size = 0;
    int rc = efs_membership_encode(&m, out, *len, &size);
    *len = size;
    return rc;
}
#define efs_kv_get(k,key,n,v,l) get_row(*(key),v,l)
''' + body + r'''
int main(void) {
    struct member_store ms = {.member_id=1, .mode=EFS_MEMBER_MODE_METADATA,
                              .state=EFS_MEMBER_FORMED, .members=original};
    char err[512];
    assert(stopped_anchors(&ms, err, sizeof(err)) == EFS_OK);
    for (int i = 1; i <= 2; ++i) {
        different = i; assert(stopped_anchors(&ms, err, sizeof(err)) == EFS_ERR_FENCED); different = 0;
        unreadable = i; assert(stopped_anchors(&ms, err, sizeof(err)) == EFS_ERR_FENCED); unreadable = 0;
    }
    absent = 1; assert(stopped_anchors(&ms, err, sizeof(err)) == EFS_ERR_FENCED);
    absent = 3; assert(stopped_anchors(&ms, err, sizeof(err)) == EFS_ERR_FENCED);
    absent = 2; different = 1; assert(stopped_anchors(&ms, err, sizeof(err)) == EFS_ERR_FENCED);
    different = 0;
    if (stopped_anchors(&ms, err, sizeof(err))) { puts(err); return 1; }
    return 0;
}
'''
        with fixture_work() as tmp:
            exe = Path(tmp) / "membership"
            subprocess.run(["cc", *cflags(), "-std=gnu11", "-UNDEBUG", "-Wall", "-Werror",
                            "-I", str(ROOT / "include"), "-I", str(ROOT / "src/server"),
                            "-x", "c", "-", str(ROOT / "src/common/membership.c"), "-o", str(exe)],
                           input=code, text=True, check=True)
            subprocess.run([str(exe)], check=True, timeout=10)

    def test_control_root_and_conflicts(self):
        self.assertIn("--metadata-only", (ROOT / "include/efs/cli_help.h").read_text())
        with fixture_work() as work:
            for suffix, opt in ((":1G", ":quota"), (",second", ","), ("", "--perf")):
                target = str(Path(work) / "control")
                cmd = ["bash", str(ROOT / "scripts/server.sh"), "127.0.0.1:24610",
                       target + suffix, "--metadata-only"]
                if not suffix:
                    cmd.append(opt)
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                self.assertNotEqual(out.returncode, 0)
                self.assertIn(opt, out.stderr)
                self.assertFalse(Path(target).exists())

    def test_daemon_gates(self):
        src = (ROOT / "src/server/efsd.c").read_text()
        self.assertIn("!metadata_only && server_writer_pool_start", src)
        self.assertIn("!metadata_only && server_packer_start", src)
        self.assertIn("!metadata_only && server_recovery_start", src)
        self.assertIn("SD_NOT_APPLICABLE", src)

    def test_bench_rate_schedule_and_percentiles(self):
        code = r'''#include <assert.h>
#include "bench_lat.h"
int main(void)
{
    assert(bench_slot_ns(1000, 0, 100) == 1000);
    assert(bench_slot_ns(1000, 3, 100) == 1000 + 30000000ull);
    assert(bench_slot_ns(0, 100000000ull, 1000) == 100000000000000ull); /* no overflow */
    uint64_t v[100];
    for (int i = 0; i < 100; i++) v[i] = (uint64_t)(100 - i);
    bench_lat_sort(v, 100);
    assert(bench_pct(v, 100, 500) == 50 && bench_pct(v, 100, 990) == 99 && bench_pct(v, 100, 1000) == 100);
    assert(bench_pct(v, 1, 990) == 1 && bench_pct(v, 0, 500) == 0);
    return 0;
}
'''
        with fixture_work() as tmp:
            exe = Path(tmp) / "lat"
            subprocess.run(["cc", *cflags(), "-std=gnu11", "-Wall", "-Werror", "-I", str(ROOT / "src/client"), "-x", "c", "-",
                            "-o", str(exe)], input=code, text=True, check=True)
            subprocess.run([str(exe)], check=True)

    def test_bench_refuses_metadata_only_at_discovery(self):
        src = (ROOT / "src/client/efs_bench.c").read_text()
        init = src[src.index("efs_client_setup_mount_token();"):src.index("efs_dcache_init();")]
        # file data needs fragment storage; --meta without --size does not
        self.assertIn("data ? efs_client_discover_mount_nodes(&g_client, host, port)", init)
        self.assertIn(": efs_client_discover_nodes(&g_client, host, port)", init)
        self.assertIn("metadata-only cluster: efs-bench needs fragment storage", init)
        self.assertIn("published_client_start(seed, export_name, write_size != 0)", src)
        self.assertEqual(src.count("efs_client_discover_nodes("), 1)

    def test_metadata_cleanup_keeps_reap(self):
        src = (ROOT / "src/server/raft_host.c").read_text()
        self.assertIn("host_reap_swept[i] = !metadata_only || !cp->lanes[i]", src)
        self.assertIn("memset(host_reap_ok, 1, m * sizeof(host_reap_ok[0]))", src)
        self.assertIn("host_gc_reap_pass(h, h->g[g].group, anchor, &reap_times)", src)


STATUS_STUB = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "efs/protocol.h"
#include "efs/common.h"
#include "efs/raft.h"
#include "efs/network.h"
#define close(fd) ((void)(fd))
static uint32_t mode, asked, both, stored;
int efs_connect_declared(const char *h, uint16_t p) { (void)h; (void)p; return 9; }
int efs_connect_tcp(const char *h, uint16_t p) { (void)h; (void)p; return 9; }
int efs_set_recv_timeout(int f, int ms) { (void)f; (void)ms; return 0; }
int efs_set_send_timeout(int f, int ms) { (void)f; (void)ms; return 0; }
int efs_fd_declare(int f) { (void)f; return EFS_OK; }
int efs_send_msg(int f, uint8_t t, const void *p, uint32_t n)
{ (void)f; (void)p; (void)n; asked = t; return 0; }
int efs_recv_msg(int f, uint8_t *t, void **r, uint32_t *n)
{
    (void)f;
    if (asked == EFS_MSG_RAFT_STATUS) { /* K475: status judges voters; the first member asked leads group 0 */
        static uint32_t nth;
        struct efs_msg_raft_status_reply *s = calloc(1, sizeof(*s));
        s->node_id = ++nth; s->ngroups = 1;
        struct efs_raft_group_status *g = &s->groups[0];
        g->hosted = 1; g->term = 1; g->voters = 7u; g->npeers = 3;
        g->role = nth == 1 ? EFS_RAFT_LEADER : EFS_RAFT_FOLLOWER;
        for (int i = 0; i < 3; i++) g->peers[i].match_age = UINT64_MAX;
        if (both) {
            s->ngroups = 2;
            s->kv_has_root = 1;
            s->formation_complete = nth <= stored;
            s->groups[1] = s->groups[0];
            s->groups[1].group = 2;
        }
        *t = EFS_MSG_RAFT_STATUS_REPLY; *n = sizeof(*s); *r = s; return 0;
    }
    if (asked != EFS_MSG_STATUS) return -1;
    *t = EFS_MSG_STATUS_REPLY; *n = sizeof(struct efs_msg_status_reply); *r = calloc(1, *n); return 0;
}
static int send_recv(int f, uint8_t msg, const void *d, uint32_t dn, uint8_t *t, void **r, uint32_t *n)
{
    (void)f; (void)d; (void)dn;
    if (mode) assert(msg != EFS_MSG_SYNC_STATS);
    if (msg != EFS_MSG_LIST_NODES) return -1;
    struct efs_msg_list_nodes_reply *l = calloc(1, sizeof(*l));
    l->node_count = 3; l->mode = mode;
    for (int i = 0; i < 3; i++) { l->nodes[i].id = (uint32_t)i + 1; strcpy(l->nodes[i].addr, "m"); l->nodes[i].port = 1; }
    *t = EFS_MSG_LIST_NODES_REPLY; *n = sizeof(*l); *r = l; return 0;
}
static int parse_host_port(const char *a, char *h, size_t n, uint16_t *p)
{ (void)a; snprintf(h, n, "m"); *p = 1; return 0; }
static uint64_t efs_capacity_logical(const uint64_t *c, uint32_t n) { (void)c; (void)n; return 0; }
'''


class Status(unittest.TestCase):
    def test_both_records_must_match_and_be_stored(self):
        src = (ROOT / "src/server/raft_host.c").read_text()
        begin = src.index("static int host_formation_complete(")
        check = src[begin:src.index("\n}", begin) + 2]
        code = r'''
#include <assert.h>
#include "efs/kv_key.h"
#include "efs/membership.h"
#define HOST_NGROUPS 2
struct host_group { int hosted, r, retired, kv_incomplete; uint64_t cursor_durable; };
struct efs_raft_host {
    int formed, kv;
    struct efs_membership members;
    struct host_group g[2];
    int formation_proved;
    struct efs_membership formation_members;
};
static int failed, pending, absent, changed, unreadable;
static uint64_t captured[] = {3, 5};
#define host_store_failed(h) failed
#define efs_raft_resync_pending(r) ((r) == pending)
#define host_capture_cursor(h,i,applied) captured[i]
static int read_record(uint32_t anchor, uint8_t *buf, uint32_t *len) {
    if (anchor == (unsigned)absent) return EFS_ERR_NOT_FOUND;
    buf[0] = anchor;
    *len = 1;
    return EFS_OK;
}
#define efs_meta_membership_get(k,a,b,n,l) read_record(a,b,l)
static int decode(uint8_t *buf, uint32_t len, struct efs_membership *out) {
    if (len != 1 || buf[0] == unreadable) return EFS_ERR_DECODE;
    *out = (struct efs_membership){.cluster = buf[0] == changed ? 8 : 7};
    return EFS_OK;
}
#define efs_membership_decode decode
#define efs_membership_equal(a,b) ((a)->cluster == (b)->cluster)
''' + check + r'''
int main(void) {
    struct efs_raft_host h = {.formed=1, .kv=1, .members={.cluster=7},
        .g={{.r=1, .hosted=1, .cursor_durable=3}, {.r=2, .hosted=1, .cursor_durable=5}}};
    assert(host_formation_complete(&h));
    /* once proved for a membership the records are not read again */
    absent = 1; assert(host_formation_complete(&h)); absent = 0;
#define host_formation_complete(h) ((h)->formation_proved = 0, host_formation_complete(h))
    for (int i = 0; i < 2; ++i) {
        absent = i+1; assert(!host_formation_complete(&h)); absent = 0;
        changed = i+1; assert(!host_formation_complete(&h)); changed = 0;
        unreadable = i+1; assert(!host_formation_complete(&h)); unreadable = 0;
        pending = i+1; assert(!host_formation_complete(&h)); pending = 0;
        --h.g[i].cursor_durable; assert(!host_formation_complete(&h)); ++h.g[i].cursor_durable;
        captured[i] = 0; assert(!host_formation_complete(&h)); captured[i] = h.g[i].cursor_durable;
    }
    failed = 1; assert(!host_formation_complete(&h));
    return 0;
}
'''
        with fixture_work() as tmp:
            exe = Path(tmp) / "stored"
            subprocess.run(["cc", *cflags(), "-std=gnu11", "-UNDEBUG", "-Wall", "-Werror",
                            "-I", str(ROOT / "include"), "-x", "c", "-", "-o", str(exe)],
                           input=code, text=True, check=True)
            subprocess.run([str(exe)], check=True, timeout=10)

    def test_metadata_only_status_says_so_and_exits_0(self):
        src = (ROOT / "src/mgmt/efs_mgmt.c").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a))]
        code = (STATUS_STUB + cut("static void format_bytes(", "/* Short STATUS probe")
                + cut("#define EFS_STATUS_PROBE_MS", "static int cmd_shrink_quota(")
                + 'int main(int c, char **v) { mode = c > 1; both = c > 2; stored = c > 3 ? atoi(v[3]) : 0; char *a[] = { "m:1" };\n'
                  '  return cmd_status(1, a); }\n')
        with fixture_work() as tmp:
            exe = Path(tmp) / "status"
            subprocess.run(["cc", *cflags(), "-std=gnu11", "-Wall", "-Werror", "-I", str(ROOT / "include"),
                            "-I", str(ROOT / "src/common"), "-x", "c", "-", "-o", str(exe)],
                           input=code, text=True, check=True)
            meta = subprocess.run([str(exe), "metadata"], text=True, capture_output=True)
            elected = subprocess.run([str(exe), "metadata", "both"], text=True, capture_output=True)
            partial = subprocess.run([str(exe), "metadata", "both", "2"], text=True, capture_output=True)
            complete = subprocess.run([str(exe), "metadata", "both", "3"], text=True, capture_output=True)
            full = subprocess.run([str(exe)], text=True, capture_output=True)
        self.assertEqual(meta.returncode, 0, meta.stdout + meta.stderr)
        for line in ("  node 1: m:1  up  metadata only", "Usable (2+1 logical): metadata only",
                     "Fragments: metadata only", "group 2 not ready", "Cluster state: UNKNOWN (3 up, 0 down)"):
            self.assertIn(line, meta.stdout)
        for word in ("used=", "quota=", "recovery", "Degraded", "Protection", "Abandoned"):
            self.assertNotIn(word, meta.stdout)
        self.assertEqual(elected.returncode, 0, elected.stdout + elected.stderr)
        self.assertIn("Raft health: group 0 ready, group 2 ready", elected.stdout)
        self.assertIn("Leaders elected for groups 0 and 2.", elected.stdout)
        self.assertNotIn("Leaders elected", meta.stdout)
        for result in (meta, elected, partial):
            self.assertIn("Formation unverified", result.stdout)
            self.assertNotIn("formation complete", result.stdout.lower())
        self.assertEqual(complete.returncode, 0, complete.stdout + complete.stderr)
        self.assertIn("Formation complete, all membership records stored.", complete.stdout)
        self.assertNotIn("Formation unverified", complete.stdout)
        self.assertNotIn("Formation unverified", full.stdout)
        self.assertIn("used=", full.stdout)
        self.assertIn("Protection:", full.stdout)


if __name__ == "__main__":
    unittest.main()
