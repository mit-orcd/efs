#!/usr/bin/env python3
"""K204: what a binary from before the batched retire does with one. Fail closed means: the apply answers
EFS_ERR_UNSUPPORTED (which halts the group) before any command of the entry is applied.

From the root of this tree:  git show <old commit>:src/server/raft_host.c > /tmp/old_raft_host.c
                             python3 scripts/evidence/k204/old_binary_refuses.py /tmp/old_raft_host.c
Compiles that file's txn_batch_shard, txn_batch_frame_check and apply_txn_batch_cmd and gives them a well-formed
batch of two TXN_RETIREs. Exit 0: refused as above. Run on this tree's own raft_host.c it exits 1 (accepted).
"""
import os, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
src = Path(sys.argv[1]).read_text()


def function(head):
    start = src.index('\n' + head) + 1
    return src[start:src.index('\n}\n', start) + 3]


prog = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/meta_cmd.h"
#include "efs/txn.h"
struct efs_raft_host { int unused; };
#define HOST_RETIRE_LEN 29u /* the tree's own source names it; an older one does not */
static int applied;
static uint32_t rd32be(const uint8_t *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }
static uint8_t efs_raft_shard_group(uint32_t shard) { return shard & 1 ? 0 : 2; }
static int apply_txn_cmd(struct efs_raft_host *h, const uint8_t *c, uint32_t n) { (void)h; (void)c; (void)n; applied++; return EFS_OK; }
''' + function('static uint32_t txn_batch_shard(') + function('static int txn_batch_frame_check(') \
    + function('static int apply_txn_batch_cmd(') + r'''
int main(void)
{
    struct efs_raft_host h = {0};
    uint8_t cmd[4 + 2 * (2 + 29)] = { EFS_MD_CMD_TXN_BATCH, EFS_MD_CMD_TXN_RETIRE, 0, 2 };
    for (int i = 0; i < 2; i++) {
        uint8_t *e = cmd + 4 + i * 31;
        e[1] = 29;
        e[2] = EFS_MD_CMD_TXN_RETIRE;
        e[3] = (uint8_t)(i + 1);     /* txid */
        e[2 + 20] = 1;               /* coordinator shard 1, group 0 */
    }
    int rc = apply_txn_batch_cmd(&h, cmd, sizeof(cmd), 0);
    printf("retire batch: apply rc=%d (UNSUPPORTED is %d), commands applied %d\n", rc, EFS_ERR_UNSUPPORTED, applied);
    return !(rc == EFS_ERR_UNSUPPORTED && applied == 0);
}
'''
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / 'old.c'
    c.write_text(prog)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wno-unused-function', f'-I{root}/include', str(c), '-o',
                    f'{tmp}/old'], check=True)
    sys.exit(subprocess.run([f'{tmp}/old']).returncode)
