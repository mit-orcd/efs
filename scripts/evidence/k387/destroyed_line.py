#!/usr/bin/env python3
"""K387 scratch (never for merge): a line for every connection the mount destroys, with the site and errno.

Run at a tree root, after probe_only.py and kept_request.py where those are used, so their sites are covered too.
`k387-destroy line=L node=N errno=E n=C`: L is the source line in the patched node_cache.c. The first 2000 per mount,
then every 100th."""
import re
from pathlib import Path

p = Path('src/client/node_cache.c')
s = p.read_text()
s, n = re.subn(r'efs_conn_destroy\(([^;]*)\);', r'k387_destroyed(__LINE__, \1);', s)
assert n >= 10, n
helper = '''
static void k387_destroyed(int line, struct efs_conn *c)
{
    static unsigned count;
    int e = errno;
    if (c) {
        unsigned k = __atomic_add_fetch(&count, 1, __ATOMIC_RELAXED);
        if (k <= 2000 || !(k % 100))
            efs_telemetry_log(0, "k387-destroy line=%d fd=%d errno=%d n=%u\\n", line, c->fd, e, k);
    }
    efs_conn_destroy(c);
}
'''
i = s.rindex('#include ')
i = s.index('\n', i) + 1
s = s[:i] + '#include <errno.h>\n#include "efs/telemetry.h"\n#include "efs/network.h"\n' + helper + s[i:]
p.write_text(s)
print(f'destroy line at {n} sites')
