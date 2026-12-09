#!/usr/bin/env python3
"""Scratch trees only: count direct (placed) and copied DATA messages in src/common/rdma_message.c, so a mounted run
shows that it reached the K270 path.  python3 gate_probe.py TREE   (then build TREE; never commit the result)"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/common/rdma_message.c'
s = p.read_text()


def edit(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


edit('int efs_rmsg_rx_feed(', '''#include <stdio.h>
static unsigned long gate_placed, gate_named_not_placed;
static void gate_count(unsigned long *c)
{
    if ((__atomic_add_fetch(c, 1, __ATOMIC_RELAXED) & 255) == 1)
        fprintf(stderr, "k270gate placed=%lu named_not_placed=%lu\\n", gate_placed, gate_named_not_placed);
}
int efs_rmsg_rx_feed(''')
edit('r->last_id=h.id; r->count++;\n            return 1;', 'r->last_id=h.id; r->count++;\n            gate_count(&gate_placed);\n            return 1;')
edit('if (reserve(r,h.total)) return fail(r);', 'if (place) gate_count(&gate_named_not_placed);\n        if (reserve(r,h.total)) return fail(r);')
p.write_text(s)
for o in Path(sys.argv[1]).rglob('*.[oa]'):  # a copied built tree must recompile with the probe's flags
    if 'deps' not in o.parts:
        o.unlink()
