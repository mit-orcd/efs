#!/usr/bin/env python3
"""D253: formation_complete says yes only when both groups' membership records are read back and on disk, and after
the first yes reads the store no more while the membership stays.
The production host_formation_complete() of raft_host.c is compiled with stubs (from astra/meta-102 0c95a0a2b5)."""
import subprocess
import tempfile
from pathlib import Path

from sanitize_env import cflags

ROOT = Path(__file__).resolve().parents[1]


class Stored:
    def check(self):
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
    int formed, kv, formation_proved;
    struct efs_membership members, formation_members;
    struct host_group g[2];
};
static int failed, pending, absent, changed, unreadable, reads;
static unsigned stored = 7;
static uint64_t captured[] = {3, 5};
#define host_store_failed(h) failed
#define efs_raft_resync_pending(r) ((r) == pending)
#define host_capture_cursor(h,i,applied) captured[i]
static int read_record(uint32_t anchor, uint8_t *buf, uint32_t *len) {
    ++reads;
    if (anchor == (unsigned)absent) return EFS_ERR_NOT_FOUND;
    buf[0] = anchor;
    *len = 1;
    return EFS_OK;
}
#define efs_meta_membership_get(k,a,b,n,l) read_record(a,b,l)
static int decode(uint8_t *buf, uint32_t len, struct efs_membership *out) {
    if (len != 1 || buf[0] == unreadable) return EFS_ERR_DECODE;
    *out = (struct efs_membership){.cluster = buf[0] == changed ? stored + 1 : stored};
    return EFS_OK;
}
#define efs_membership_decode decode
#define efs_membership_equal(a,b) ((a)->cluster == (b)->cluster)
''' + check + r'''
int main(void) {
    struct efs_raft_host h = {.formed=1, .kv=1, .members={.cluster=7},
        .g={{.r=1, .hosted=1, .cursor_durable=3}, {.r=2, .hosted=1, .cursor_durable=5}}};
    for (int i = 0; i < 2; ++i) {
        absent = i+1; assert(!host_formation_complete(&h)); absent = 0;
        changed = i+1; assert(!host_formation_complete(&h)); changed = 0;
        unreadable = i+1; assert(!host_formation_complete(&h)); unreadable = 0;
        --h.g[i].cursor_durable; assert(!host_formation_complete(&h)); ++h.g[i].cursor_durable;
        captured[i] = 0; assert(!host_formation_complete(&h)); captured[i] = h.g[i].cursor_durable;
    }
    assert(host_formation_complete(&h));
    int proved = reads;
    for (int i = 0; i < 100; ++i) assert(host_formation_complete(&h));
    assert(reads == proved);
    for (int i = 0; i < 2; ++i) {
        pending = i+1; assert(!host_formation_complete(&h)); pending = 0;
        h.g[i].retired = 1; assert(!host_formation_complete(&h)); h.g[i].retired = 0;
        h.g[i].kv_incomplete = 1; assert(!host_formation_complete(&h)); h.g[i].kv_incomplete = 0;
        h.g[i].hosted = 0; assert(!host_formation_complete(&h)); h.g[i].hosted = 1;
    }
    failed = 1; assert(!host_formation_complete(&h)); failed = 0;
    assert(host_formation_complete(&h) && reads == proved);
    h.members.cluster = 8; assert(!host_formation_complete(&h) && reads > proved);
    stored = 8; assert(host_formation_complete(&h));
    proved = reads; assert(host_formation_complete(&h) && reads == proved);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "stored"
            subprocess.run(["cc", *cflags(), "-std=gnu11", "-UNDEBUG", "-Wall", "-Werror",
                            "-I", str(ROOT / "include"), "-x", "c", "-", "-o", str(exe)],
                           input=code, text=True, check=True)
            subprocess.run([str(exe)], check=True, timeout=10)


if __name__ == '__main__':
    Stored().check()
    print('D253 formation complete PASS')
