#!/usr/bin/env python3
"""D253 piece 1: every function moved out of src/server/store.c has the text it had before.

Usage: moved_functions.py BASE   (the commit before the move). Exit 1 if a body differs, is missing or is left behind.
The one change allowed: make_dir_for_file{,_hint} lose `static`, because another file now calls them."""
import re
import subprocess
import sys

MOVED = {
    'cluster_nodes': ['make_dir_up', 'make_dir', 'make_dir_for_file_hint', 'make_dir_for_file'],
    'meta_nodes': ['server_format_storage_paths', 'server_local_node', 'server_dedupe_nodes_locked',
                   'server_sync_local_membership', 'nodes_path_at', 'server_nodes_mark_dirty',
                   'server_nodes_flush_dirty', 'server_save_nodes', 'server_load_nodes'],
    'meta_rejoin': ['server_rejoin_cluster'],
    'server_health': ['server_gc_status'],
}


def definition(text, name):
    m = [x for x in re.finditer(r'^[A-Za-z_][^\n;=]*\b%s\([^;{]*\)\n\{\n' % name, text, re.M)]
    if not m:
        return None
    assert len(m) == 1, name
    return text[m[0].start():text.index('\n}\n', m[0].end()) + 3]


def main():
    base = subprocess.check_output(['git', 'show', sys.argv[1] + ':src/server/store.c'], text=True)
    left = open('src/server/store.c').read()
    bad = 0
    for unit, names in MOVED.items():
        text = open('src/server/%s.c' % unit).read()
        for name in names:
            before, after = definition(base, name), definition(text, name)
            if before and name.startswith('make_dir_for_file'):
                before = before.removeprefix('static ')
            same = before is not None and before == after and definition(left, name) is None
            bad += not same
            print('%-9s %-30s %4d lines -> %s.c' % ('same' if same else 'DIFFERS', name,
                                                    before.count('\n') if before else 0, unit))
    print('%d moved, %d differ' % (sum(map(len, MOVED.values())), bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
