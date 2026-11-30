#!/usr/bin/env python3
"""D4: extracted simulator call sites, independent BE64 oracle and mutants.

No libefs build is needed. Extraction preserves function bodies verbatim; the
small directory stubs observe command bytes and decoded inode identities.
"""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    match = re.search(r'^(?:static )?(?:int|void|uint64_t|uint32_t) ' + name + r'\(', source, re.M)
    assert match, name
    start = source.index('{', match.start())
    depth = 1
    end = start + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[match.start():end] + '\n'


DIR = (ROOT / 'src/sim/sim_dir.c').read_text()
RAFT = (ROOT / 'src/sim/sim_raft.c').read_text()
HEADER = r'''
#include "sim_internal.h"
#include "efs/byteorder.h"
#include "efs/dir_layout.h"
#include "efs/kv_key.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#define RAFT_HDR 86
static uint8_t captured[10];
static uint64_t observed;
int sim_raft_propose_group(struct efs_sim *sim, uint8_t group,
                          const uint8_t *cmd, uint32_t n) {
    (void)sim; (void)group; assert(n == 10); memcpy(captured, cmd, n); return EFS_OK;
}
int efs_meta_dir_begin_split(struct efs_kv *kv, efs_ino_t dir) {
    (void)kv; observed = dir; return EFS_OK;
}
int efs_meta_dir_migrate_one(struct efs_kv *kv, efs_ino_t dir) {
    (void)kv; observed = dir; return EFS_OK;
}
int efs_meta_dir_finish_hashed(struct efs_kv *kv, efs_ino_t dir) {
    (void)kv; observed = dir; return EFS_OK;
}
static void oracle(uint8_t *p, uint64_t v) {
    for (unsigned i = 0; i < 8; i++) p[i] = (uint8_t)(v >> (56 - 8*i));
}
'''
MAIN = r'''
int main(void) {
    const uint64_t values[] = {0, 1, UINT64_MAX, UINT64_C(0x8000000000000000),
                              UINT64_C(0x0123456789abcdef)};
    const unsigned offsets[] = {2,18,26,34,46,54,62,70,86};
    struct sim_server server = {0};
    server.disk = (struct efs_kv *)&server;
    for (unsigned vi = 0; vi < 5; vi++) {
        uint64_t v = values[vi];
        uint8_t expected[98] = {0}, *packed, *unused;
        uint32_t plen;
        struct efs_raft_msg m = {0}, decoded;
        m.boot_id = m.term = m.last_log_index = m.last_log_term = v;
        m.prev_index = m.prev_term = m.leader_commit = m.match_index = v;
        m.nentries = 1; m.entries[0].term = v;
        expected[85] = 1;
        for (unsigned i = 0; i < 9; i++) oracle(expected + offsets[i], v);
        assert(pack_raft_ev(&m, &packed, &plen) == EFS_OK);
        assert(plen == sizeof(expected));
        assert(memcmp(packed, expected, plen) == 0);
        free(packed);
        assert(propose_dir(NULL, EFS_MD_DIR_BEGIN, v) == EFS_OK);
        uint8_t dir_expected[10] = {EFS_MD_CMD_DIR, EFS_MD_DIR_BEGIN};
        oracle(dir_expected + 2, v);
        assert(memcmp(captured, dir_expected, 10) == 0);
        for (unsigned off = 0; off < 8; off++) {
            uint8_t buf[128], before[128];
            uint8_t codec[24], codec_expected[24];
            memset(codec, 0xa5, sizeof(codec));
            memset(codec_expected, 0xa5, sizeof(codec_expected));
            oracle(codec_expected + off, v);
            efs_store_be64(codec + off, v);
            assert(memcmp(codec, codec_expected, sizeof(codec)) == 0);
            assert(efs_load_be64(codec + off) == v);
            memset(buf, 0xa5, sizeof(buf));
            memcpy(buf + off, expected, sizeof(expected));
            memcpy(before, buf, sizeof(buf));
            assert(unpack_raft_ev(buf + off, sizeof(expected), &decoded, &unused) == EFS_OK);
            assert(decoded.boot_id == v && decoded.term == v);
            assert(decoded.last_log_index == v && decoded.last_log_term == v);
            assert(decoded.prev_index == v && decoded.prev_term == v);
            assert(decoded.leader_commit == v && decoded.match_index == v);
            assert(decoded.nentries == 1 && decoded.entries[0].term == v);
            assert(memcmp(buf, before, sizeof(buf)) == 0);
            memset(buf, 0xa5, sizeof(buf));
            memcpy(buf + off, dir_expected, 10);
            memcpy(before, buf, sizeof(buf));
            observed = ~v;
            assert(sim_dir_apply(&server, EFS_RAFT_GROUP_SHARD, buf + off, 10, 1) == EFS_OK);
            assert(observed == v);
            assert(memcmp(buf, before, sizeof(buf)) == 0);
        }
    }
    return 0;
}
'''


def build_source(directory=DIR, raft=RAFT):
    # Include the baseline local helpers when checking behavior on the parent.
    locals_ = ''.join(function(raft, n) for n in ('wr64', 'rd64')
                      if re.search(r'\b' + n + r'\(', raft))
    return HEADER + locals_ + function(directory, 'sim_dir_apply') + function(directory, 'propose_dir') + function(raft, 'unpack_raft_ev') + function(raft, 'pack_raft_ev') + MAIN


def run(source, directory, label, expected_pass=True):
    c = directory / (label + '.c')
    exe = directory / label
    c.write_text(source)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=c11', '-Wall', '-Wextra', '-Werror', '-I' + str(ROOT / 'include'),
        '-I' + str(ROOT / 'src/sim'), str(c), '-o', str(exe)], check=True)
    result = subprocess.run(wrap() + [str(exe)], capture_output=True, text=True)
    assert (result.returncode == 0) == expected_pass, (label, result.returncode, result.stderr)
    print(('PASS ' if expected_pass else 'KILLED ') + label)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--behavior-only', action='store_true', help='allow baseline duplicate helpers')
    args = parser.parse_args()
    if not args.behavior_only:
        for text in (DIR, RAFT):
            assert not re.search(r'\b(?:wr64|rd64)\s*\(', text), 'duplicate codec remains'
            assert 'efs/byteorder.h' in text
        print('PASS duplicate-elimination')
    with tempfile.TemporaryDirectory(prefix='efs-sim-be64-') as tmp:
        directory = Path(tmp)
        source = build_source()
        run(source, directory, 'call-sites')
        if not args.behavior_only:
            # Compile-valid changes at actual call sites, not a failing mock oracle.
            mutants = {
                'width': source.replace('efs_store_be64(p + 2, msg->boot_id)', 'efs_store_be32(p + 2, (uint32_t)msg->boot_id)'),
                'endian': source.replace('efs_store_be64(p + 2, msg->boot_id)', 'efs_store_le32(p + 2, (uint32_t)msg->boot_id)'),
                'call-offset': source.replace('efs_store_be64(cmd + 2, dir)', 'efs_store_be64(cmd + 1, dir)'),
                'read-offset': source.replace('efs_load_be64(cmd + 2)', 'efs_load_be64(cmd + 1)'),
                'raft-read-offset': source.replace('efs_load_be64(p + 18)', 'efs_load_be64(p + 17)'),
            }
            for name, mutant in mutants.items():
                assert mutant != source, name
                run(mutant, directory, name, expected_pass=False)
