#!/usr/bin/env python3
"""K634. Run with libefs.a built and TMPDIR on the test volume.
Use --baseline for the two equal rate samples on the test commit only.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from sanitize_env import cflags, libefs

root = Path(__file__).resolve().parents[1]
host = (root / 'src/server/raft_host.c').read_text()
handler = (root / 'src/server/handler.c').read_text()


def cut(name, source=host):
    start = re.search(r'^(?:static )?(?:inline )?\w+ ' + name + r'\([^;{]+\)\s*\n\{', source, re.M)
    assert start, name
    return source[start.start():source.index('\n}', start.end()) + 2] + '\n'


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    (tmp / 'proof.h').write_text(''.join(map(cut, [
        'host_read_mark_group', 'host_read_mark', 'server_raft_host_read_stamp',
        'server_raft_host_read_stable', 'host_read_index', 'host_read_index_pair'])))
    (tmp / 'lookup.h').write_text(
        host[host.index('struct host_txn_read_context {'):host.index('static void stat_to_inode(')] +
        ''.join(map(cut, ['stat_to_inode', 'host_read_inode_lanes_reuse', 'host_read_inode_lanes_covered',
                          'host_lookup_once'])) + cut('stamped_send', handler))
    exe = tmp / 'lookup'
    subprocess.run(['cc', '-O2', '-std=gnu11', '-D_GNU_SOURCE', '-Iinclude', '-Isrc/server', '-Ideps/blake3',
                    '-I' + d, 'tests/k634_lookup.c', *cflags(), libefs(), '-lpthread', '-lm', '-ldl', '-libverbs',
                    '-o', exe], cwd=root, check=True)
    sys.exit(subprocess.call([exe, *sys.argv[1:]]))
