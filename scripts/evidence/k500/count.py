#!/usr/bin/env python3
"""Scratch-build counters for the K500 cell; applies to 512497048c74 and 406d747d0d09 alike. usage: count.py TREE

window  a flush or replay moved an entry's base_gen to a newer row while the entry's whole object was uploaded and not
        reported (the critical state)
moved   a whole object's record left with a base other than the one its PUT was given (includes a base moved by this
        mount's own earlier commit)
Printed at unmount: "efs: k500 window=N moved=N"."""
from pathlib import Path
import sys

tree = Path(sys.argv[1])
w = tree / 'src/client/write.c'
s = w.read_text()


def put(old, new, count):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


put('struct put_id {\n', 'uint64_t g_k500_window, g_k500_moved;\nstruct put_id {\n', 1)
# putid_fill and dcache_object_of: the record arrives with the entry's base_gen
put('        if (p->delta_len)\n            rec->base_gen = p->span_base_gen;\n',
    '        if (!p->delta_len && rec->base_gen != p->span_base_gen)\n'
    '            __atomic_fetch_add(&g_k500_moved, 1, __ATOMIC_RELAXED);\n'
    '        if (p->delta_len)\n            rec->base_gen = p->span_base_gen;\n', 1)
put('        if (e->object_delta_len)\n            rec->base_gen = e->object_span_base_gen;\n',
    '        if (!e->object_delta_len && rec->base_gen != e->object_span_base_gen)\n'
    '            __atomic_fetch_add(&g_k500_moved, 1, __ATOMIC_RELAXED);\n'
    '        if (e->object_delta_len)\n            rec->base_gen = e->object_span_base_gen;\n', 1)
# the two places that move base_gen before (steal) or whatever (replay) the second PUT's result
WINDOW = ('%sif (e->object_gen && !e->object_delta_len && e->base_gen != bg &&\n'
          '%s    (e->committed_object != e->object_gen || e->committed_seq != e->object_seq))\n'
          '%s    __atomic_fetch_add(&g_k500_window, 1, __ATOMIC_RELAXED);\n')
put('            e->base_gen != EFS_CHUNK_BASE_UNCOND)\n            e->base_gen = bg;\n        pthread_mutex_unlock(mu);',
    '            e->base_gen != EFS_CHUNK_BASE_UNCOND) {\n' + WINDOW % ((' ' * 12,) * 3) +
    '            e->base_gen = bg;\n        }\n        pthread_mutex_unlock(mu);', 1)
put('        if (e->base_gen != EFS_CHUNK_BASE_UNCOND)\n            e->base_gen = bg;\n        /* The image now rests',
    '        if (e->base_gen != EFS_CHUNK_BASE_UNCOND) {\n' + WINDOW % ((' ' * 12,) * 3) +
    '            e->base_gen = bg;\n        }\n        /* The image now rests', 1)
w.write_text(s)
r = tree / 'src/client/inode_rpc.c'
s = r.read_text()
put('    efs_degraded_totals_report(stderr);\n',
    '    efs_degraded_totals_report(stderr);\n'
    '    {\n        extern uint64_t g_k500_window, g_k500_moved;\n'
    '        fprintf(stderr, "efs: k500 window=%llu moved=%llu\\n", (unsigned long long)g_k500_window,\n'
    '                (unsigned long long)g_k500_moved);\n    }\n', 1)
r.write_text(s)
print('counters in', tree)
