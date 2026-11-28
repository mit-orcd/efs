#!/usr/bin/env python3
"""raft_host.c stack frames per tree, built with each tree's own Makefile flags plus -fstack-usage (gcc).
usage: frames.py BASE_TREE NEW_TREE. Prints the named frames and every frame that differs by name."""
import shlex, subprocess, sys, tempfile

NAMES = ('server_raft_host_mkdir', 'server_raft_host_rmdir', 'host_hashed_create_txn', 'server_raft_host_link',
         'server_raft_host_rename_at', 'host_unlink_txn', 'host_prep_dentry_value', 'apply_create_cmd')


def frames(root):
    made = subprocess.run(['make', '-s', '-f', 'Makefile', '-f', '-', 'print-flags'], cwd=root, check=True,
                          input='print-flags:\n\t@:\n$(info $(CC))\n$(info $(CFLAGS) $(INCLUDES))\n',
                          capture_output=True, text=True).stdout.strip().split('\n', 1)
    out = {}
    for source in ('src/server/raft_host.c', 'src/meta/meta_apply/create.c'):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(shlex.split(made[0]) + shlex.split(made[1]) +
                           ['-fstack-usage', '-Isrc/server', '-c', source, '-o', d + '/o.o'], cwd=root, check=True)
            for line in open(d + '/o.su'):
                name, n, _ = line.split('\t')
                f = name.split(':')[-1].split('.')[0]
                out[f] = max(int(n), out.get(f, 0))
    return out


a, b = (frames(t) for t in sys.argv[1:3])
for n in NAMES + ('create_file_batch', 'mkdir_batch', 'create_name_busy'):
    print(f'{n:32} {a.get(n, "-")!s:>8} {b.get(n, "-")!s:>8}')
print('all frames that differ by name:')
for n in sorted(set(a) | set(b)):
    if a.get(n) != b.get(n):
        print(' ', n, a.get(n, '-'), b.get(n, '-'))
