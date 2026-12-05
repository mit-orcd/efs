#!/usr/bin/env python3
"""Count the segments one retire_some() call retires (K), for the commit-roots
page (docs/status/2026-12/commit-roots-20261204.md, piece 2).

Usage: python3 scripts/evidence/commitroots/retire_k_patch.py TREE
Patches TREE/src/server/reclaim.c in place: one telemetry line per
retire_some() call that ran the root sync or retired a segment,
  commitroots-k: segs=K synced=S held_us=H sync_us=Y noop_before=N
where held_us is the time rj.mu was held in the call (sync excluded),
sync_us the server_gc_sync_roots time, and noop_before the calls since the
last line that neither synced nor retired. Evidence only: apply in a host
tree, never commit the result into src/.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/server/reclaim.c'
s = p.read_text()
assert 'commitroots-k' not in s, 'already patched'


def rep(a, b):
    global s
    assert s.count(a) == 1, 'patch point not unique: ' + a[:60]
    s = s.replace(a, b)


rep('''    int synced = 0;
    uint64_t covered = 0;
    pthread_mutex_lock(&rj.mu);
''', '''    int synced = 0;
    uint64_t covered = 0;
    static uint64_t k_noop;
    uint64_t k_sync_us = 0, k_t0;
    uint32_t k_segs = 0;
    pthread_mutex_lock(&rj.mu);
    k_t0 = now_us();
''')
rep('''            int src = server_gc_sync_roots(rj.s);
''', '''            uint64_t k_s0 = now_us();
            int src = server_gc_sync_roots(rj.s);
            k_sync_us += now_us() - k_s0;
''')
rep('''        rj.nseg--;
    }
    pthread_mutex_unlock(&rj.mu);
}
''', '''        rj.nseg--;
        k_segs++;
    }
    uint64_t k_held = now_us() - k_t0 - k_sync_us;
    pthread_mutex_unlock(&rj.mu);
    if (!synced && !k_segs) {
        k_noop++;
    } else {
        efs_telemetry_log(0, "commitroots-k: segs=%u synced=%d held_us=%llu sync_us=%llu noop_before=%llu\\n",
                          k_segs, synced, (unsigned long long)k_held, (unsigned long long)k_sync_us,
                          (unsigned long long)k_noop);
        k_noop = 0;
    }
}
''')
p.write_text(s)
print('patched', p)
