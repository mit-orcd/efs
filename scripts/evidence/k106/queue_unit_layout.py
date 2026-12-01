#!/usr/bin/env python3
"""K106 follow-up a: test_node_waiter_cut.py compiles a slice of node_cache.c that starts at node_cut_slot_locked(),
so the code any-reply-queue.patch adds above it is missing there. In a SCRATCH copy of a patched tree this moves
node_answers_locked() into the slice and repeats the two tentative definitions beside it; no behaviour changes.
  python3 scripts/evidence/k106/queue_unit_layout.py <patched scratch tree>
  then, in that tree, every `test_node_waiter_cut.py <scenario>` line of its Makefile."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/node_cache.c'
s = p.read_text()
a = s.index('/* K106, conn_lock[idx] held: has the member answered')
b = s.index('void efs_client_node_note_ok(', a)
fn = s[a:b]
s = s[:a] + s[b:]
at = s.index('/* K106, conn_lock[idx] held: TCP accepted and the declaration unanswered')
decl = 'static int64_t node_reply_ms[EFS_MAX_NODES];\nstatic int node_noaccept[EFS_MAX_NODES];\n\n'
p.write_text(s[:at] + decl + fn + s[at:])
print('moved', len(fn), 'bytes')
