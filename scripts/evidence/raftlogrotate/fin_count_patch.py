#!/usr/bin/env python3
"""Count the transaction finisher's queue waits, for the raftlogrotate page
(docs/status/2026-12/raftlogrotate-lock-20261204.md, piece 2).

Usage: python3 scripts/evidence/raftlogrotate/fin_count_patch.py TREE
Patches TREE/src/server/raft_host.c in place:
- host_fin_take logs every item it takes from the ring:
  raftlogrotate-fin-item: kind=<0 full finish|1 retire-only|2 ABORT hand-off> wait_us=<now - born_ns>
- host_fin_thread logs every host_fin_one call:
  raftlogrotate-fin-one: kind= us=<its duration> dropped=<fin_dropped grew>
Evidence only: apply in a host tree, never commit the result into src/.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = p.read_text()
assert 'raftlogrotate-fin' not in s, 'already patched'


def rep(a, b):
    global s
    assert s.count(a) == 1, 'patch point count %d: %s' % (s.count(a), a[:60])
    s = s.replace(a, b)


rep('static uint32_t host_fin_take(struct efs_raft_host *h', '''/* raftlogrotate evidence (fin_count_patch.py) */
static void rlf_note(int kind, uint64_t wait_ns)
{
    efs_telemetry_log(0, "raftlogrotate-fin-item: kind=%d wait_us=%llu\\n", kind,
                      (unsigned long long)(wait_ns / 1000u));
}
static uint32_t host_fin_take(struct efs_raft_host *h''')
rep('        r[n].t = h->fin[h->fin_head].t;\n', '''        rlf_note(1, now_ns() - h->fin[h->fin_head].born_ns);
        r[n].t = h->fin[h->fin_head].t;
''')
rep('        *it = h->fin[h->fin_head];\n', '''        *it = h->fin[h->fin_head];
        rlf_note(it->retire_only == HOST_FIN_ABORT ? 2 : it->retire_only, now_ns() - it->born_ns);
''')
rep('            host_fin_one(h, &it);', '''        {
            uint64_t t0 = now_ns(), d0 = __atomic_load_n(&h->fin_dropped, __ATOMIC_RELAXED);
            host_fin_one(h, &it);
            efs_telemetry_log(0, "raftlogrotate-fin-one: kind=%d us=%llu dropped=%d\\n",
                              it.retire_only, (unsigned long long)((now_ns() - t0) / 1000u),
                              __atomic_load_n(&h->fin_dropped, __ATOMIC_RELAXED) != d0);
        }''')
p.write_text(s)
print('raftlogrotate finisher count patch applied')
