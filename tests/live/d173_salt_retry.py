#!/usr/bin/env python3
"""Exercise the production host_form loop with deterministic group 2 replies.

No daemon or socket. Group 0 already formed with a different membership.
Use the real membership codec to check both payloads on every attempt.
"""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / 'tests'))
from sanitize_env import cflags  # noqa: E402

HARNESS = r'''
#include "efs/byteorder.h"
#include "efs/kv_key.h"
#include "efs/membership.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <unistd.h>

struct efs_raft_host {
    int stopping;
    uint64_t salt;
    uint32_t mb_g2_copied;
};

static const struct efs_membership want = {
    .count = 3, .formed = 3, .cluster = 37,
    .m = {{1, 24201, 11, "a"}, {2, 24202, 12, "b"}, {3, 24203, 13, "c"}}};
static const struct efs_membership prior = {
    .count = 4, .formed = 3, .cluster = 0x1234567887654321ULL,
    .m = {{1, 24201, 11, "a"}, {2, 24202, 12, "b"}, {3, 24203, 13, "c"},
          {4, 24204, 14, "d"}}};

static int fail_encoding, fail_count, transient, final_rc;
static int encodes, proposals, reads, notices, attempts, pauses;

static int encode(const struct efs_membership *m, uint8_t *out, size_t cap, size_t *len)
{
    /* A short output buffer makes the real encoder reject this step. */
    ++encodes;
    return efs_membership_encode(m, out, encodes == fail_encoding ? 0 : cap, len);
}

static int host_propose_wait(struct efs_raft_host *h, uint8_t group,
                             const uint8_t *cmd, uint32_t len, int *hint)
{
    struct efs_membership got;
    assert(hint && h->mb_g2_copied == 0);
    if (group == EFS_RAFT_GROUP_SHARD) {
        ++proposals;
        assert(proposals == 1 && !reads && !notices && !attempts);
        assert(len > 25 && cmd[0] == EFS_MD_CMD_MKFS && efs_load_be64(cmd + 9) == want.cluster);
        assert(efs_membership_decode(cmd + 25, len - 25, &got) == EFS_OK);
        assert(efs_membership_equal(&got, &want));
        return EFS_OK;
    }
    assert(group == EFS_RAFT_GROUP_SHARD2 && reads == 1 && notices == 1);
    assert(len > 13 && cmd[0] == EFS_MD_CMD_SALT && efs_load_be32(cmd + 1) == efs_kv_anchor_shard(2));
    assert(efs_load_be64(cmd + 5) == prior.cluster);
    assert(efs_membership_decode(cmd + 13, len - 13, &got) == EFS_OK);
    assert(efs_membership_equal(&got, &prior));
    ++attempts;
    assert(attempts <= 200);
    return attempts <= fail_count ? transient : final_rc;
}

static int host_mkfs_committed(struct efs_raft_host *h, struct efs_membership *m, uint64_t *salt)
{
    (void)h;
    assert(proposals == 1 && !reads);
    ++reads;
    *m = prior;
    *salt = prior.cluster;
    return EFS_OK;
}

static int host_formation_notify(struct efs_raft_host *h, const struct efs_membership *m)
{
    assert(h->salt == prior.cluster && efs_membership_equal(m, &prior));
    ++notices;
    return EFS_OK;
}

static int delay(unsigned usec)
{
    assert(usec == 50000 && attempts > 0);
    ++pauses;
    return 0;
}

#define host_accepting(h) (!(h)->stopping)
#define usleep delay
#define efs_membership_encode encode
#define efs_telemetry_log(...) ((void)0)
#define now_ns() 100ULL
#define wr32be efs_store_be32
#define wr64be efs_store_be64

@HOST_FORM@

static int run(const char *name, int err, int n, int end, int encode_at,
               int expected, int expected_calls)
{
    struct efs_raft_host h = {0};
    h.stopping = n == -1;
    int hint = -1;
    encodes = proposals = reads = notices = attempts = pauses = 0;
    transient = err; fail_count = h.stopping ? 1 : n; final_rc = end; fail_encoding = encode_at;
    int rc = host_form(&h, &want, &hint);
    int formed = encode_at != 1;
    int delays = expected_calls > 0 ? expected_calls - 1 : 0;
    int ok = rc == expected && attempts == expected_calls &&
             (pauses == delays || (n == 200 && pauses == 200)) &&
             encodes == 1 + formed && proposals == formed && reads == formed && notices == formed &&
             h.mb_g2_copied == (expected == EFS_OK ? prior.count : 0);
    printf("%s %s SALT calls=%d expected=%d pauses=%d rc=%d expected=%d copied=%u\n",
           ok ? "PASS" : "FAIL", name, attempts, expected_calls, pauses, rc, expected, h.mb_g2_copied);
    return !ok;
}

int main(void)
{
    int failed = run("immediate", 0, 0, EFS_OK, 0, EFS_OK, 1);
#define TRANSIENT(code) failed += run(#code, code, 1, EFS_OK, 0, EFS_OK, 2)
    TRANSIENT(EFS_ERR_NOT_PRIMARY);
    TRANSIENT(EFS_ERR_BUSY);
    TRANSIENT(EFS_ERR_NO_QUORUM);
    TRANSIENT(EFS_ERR_AGAIN);
    TRANSIENT(EFS_ERR_NET);
    failed += run("last attempt", EFS_ERR_BUSY, 199, EFS_OK, 0, EFS_OK, 200);
    failed += run("exhausted", EFS_ERR_BUSY, 200, EFS_OK, 0, EFS_ERR_BUSY, 200);
    failed += run("stopping", EFS_ERR_BUSY, -1, EFS_OK, 0, EFS_ERR_BUSY, 1);
    failed += run("permanent", 0, 0, EFS_ERR_IO, 0, EFS_ERR_IO, 1);
    failed += run("permanent after busy", EFS_ERR_BUSY, 1, EFS_ERR_IO, 0, EFS_ERR_IO, 2);
    failed += run("MKFS encoding", 0, 0, EFS_OK, 1, EFS_ERR_INVAL, 0);
    failed += run("SALT encoding", 0, 0, EFS_OK, 2, EFS_ERR_INVAL, 0);
    return failed != 0;
}
'''


def main():
    source = (ROOT / 'src/server/raft_host.c').read_text()
    start = source.index('static int host_form(')
    body = source[start:source.index('\n}', start) + 2]
    work = Path(tempfile.mkdtemp(prefix='d173-salt-'))
    print('kept', work, flush=True)
    unit = work / 'salt.c'
    unit.write_text(HARNESS.replace('@HOST_FORM@', body))
    binary = work / 'salt'
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + [
        *cflags(), '-std=gnu11', '-UNDEBUG', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'include'),
        str(unit), str(ROOT / 'src/common/membership.c'), '-o', str(binary)], check=True)
    return subprocess.run([str(binary)], timeout=10).returncode


if __name__ == '__main__':
    sys.exit(main())
