#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only: switch K211's member turn and park off, to see whether the range turn replaces them.
p = 'src/server/raft_host.c'
t = open(p).read()
for a in ('    host_turn_release_mine();\n    if (efs_meta_apply_append_state(h->kv, ino, &wm, &frontier, &nopen) != EFS_OK || !wm)',
          '    uint64_t us = host_park_us(a->remaining_ms);\n\n    if (!us || a->server'):
    assert t.count(a) == 1, a
    head = a.split('\n', 1)[0]
    t = t.replace(a, a.replace(head + '\n', head + '\n    if (getenv("K388_NOPARK"))\n        return;\n', 1))
open(p, 'w').write(t)
