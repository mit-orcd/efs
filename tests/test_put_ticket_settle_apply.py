#!/usr/bin/env python3
"""SETTLE apply preserves validation, group refusal and ordered stop semantics.

Compile the production helper with controlled decoder/settler outcomes. Real
wire decoding and KV settlement are covered by test_put_ticket; the unchanged
GCC frame gate measures this helper and the dispatcher with normal flags.
"""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile
import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('__attribute__((noinline))\nstatic int apply_put_ticket_settle_cmd(')
helper = s[a:s.index('\n}', a) + 2]
code = r'''
#include "efs/put_ticket.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#include <string.h>
struct efs_raft_host { struct efs_kv *kv; };
static unsigned count, calls, decode_calls, stop_at;
static int decode_rc, settle_rc;
static uint8_t command[1];
uint32_t efs_kv_lane_shard(efs_ino_t ino, uint8_t lane)
{
    assert(ino == 4097 && lane == 0);
    return 1;
}
static int host_unpack_settle(const uint8_t *cmd, uint32_t clen,
                              struct efs_put_ticket *tickets, uint32_t *n)
{
    assert(cmd == command && clen == sizeof(command));
    decode_calls++;
    if (decode_rc) return decode_rc;
    assert(count && count <= EFS_PUT_TICKET_SETTLE_MAX);
    memset(tickets, 0, count * sizeof(*tickets));
    for (unsigned i = 0; i < count; i++) {
        tickets[i].ino = 4097;
        tickets[i].id.seq = i + 1;
    }
    *n = count;
    return EFS_OK;
}
static unsigned reject_flag, rejects; /* the count byte says reject-only; the number of rejects done */
int efs_put_ticket_settle_reject_only(const uint8_t *cmd){(void)cmd;return (int)reject_flag;}
int efs_put_ticket_reject_only(struct efs_kv *kv, const struct efs_put_ticket *t){assert(kv==(struct efs_kv *)command&&t->id.seq==1);rejects++;return EFS_OK;}
int efs_put_ticket_settle(struct efs_kv *kv, const struct efs_put_ticket *t)
{
    assert(kv == (struct efs_kv *)command);
    assert(decode_calls == 1 && t->id.seq == calls + 1);
    calls++;
    return calls == stop_at ? settle_rc : EFS_OK;
}
''' + helper + r'''
int main(void)
{
    struct efs_raft_host h = { .kv = (struct efs_kv *)command };
    uint8_t group = efs_raft_shard_group(efs_kv_lane_shard(4097, 0));
    const int errors[] = { EFS_ERR_IO, EFS_ERR_NOMEM, EFS_ERR_BUSY,
                          EFS_ERR_INVAL, EFS_ERR_PROTO, EFS_ERR_NOT_FOUND };
    count = EFS_PUT_TICKET_SETTLE_MAX;
    for (unsigned e = 0; e < sizeof(errors)/sizeof(errors[0]); e++) {
        decode_rc = errors[e]; calls = decode_calls = 0;
        assert(apply_put_ticket_settle_cmd(&h, command, sizeof(command), group) == errors[e]);
        assert(!calls && decode_calls == 1);
    }
    decode_rc = EFS_OK; calls = decode_calls = 0;
    assert(apply_put_ticket_settle_cmd(&h, command, sizeof(command), group ^ 1) == EFS_ERR_INVAL);
    assert(!calls && decode_calls == 1);
    for (count = 1; count <= EFS_PUT_TICKET_SETTLE_MAX; count++) {
        stop_at = 0; calls = decode_calls = 0;
        assert(apply_put_ticket_settle_cmd(&h, command, sizeof(command), group) == EFS_OK);
        assert(calls == count && decode_calls == 1);
        for (stop_at = 1; stop_at <= count; stop_at++) {
            for (unsigned e = 0; e < sizeof(errors)/sizeof(errors[0]); e++) {
                settle_rc = errors[e]; calls = decode_calls = 0;
                int want = settle_rc == EFS_ERR_IO || settle_rc == EFS_ERR_NOMEM ? settle_rc : EFS_OK;
                assert(apply_put_ticket_settle_cmd(&h, command, sizeof(command), group) == want);
                assert(calls == stop_at && decode_calls == 1);
            }
        }
    }
    /* K225: the reject-only form rejects its one ticket and never settles (retires) */
    reject_flag = 1; count = 1; stop_at = 0; calls = decode_calls = rejects = 0;
    assert(apply_put_ticket_settle_cmd(&h, command, sizeof(command), group) == EFS_OK);
    assert(!calls && rejects == 1 && decode_calls == 1);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-settle-apply-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + [
        '-std=c99', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
        str(p), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)
print('SETTLE apply: decode/group refusal, 1..32 tickets, every stop position and error class PASS')
