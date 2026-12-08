#!/usr/bin/env python3
"""A11-G merge-read cost probe, scratch copy only (apply after probe.py). usage: cost.py TREE

With A11G_COST=FILE, efs-fuse appends one line per flush merge-base fetch: `ns spans` (time to read the base and
overlay its spans, and how many span objects that took)."""
import sys
from pathlib import Path


def sub(name, old, new):
    path = Path(sys.argv[1]) / name
    src = path.read_text()
    if src.count(old) != 1:
        sys.exit('cost: anchor found %d times: %r' % (src.count(old), old))
    path.write_text(src.replace(old, new))


head = 'static int overlay_one_delta_ex('
sub('src/client/read.c', head, '__thread unsigned a11g_overlays;\n' + head)
path = Path(sys.argv[1]) / 'src/client/read.c'
src = path.read_text()
brace = src.index('\n{\n', src.index(head)) + 3
path.write_text(src[:brace] + '    a11g_overlays++;\n' + src[brace:])
call = '    BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, obs,\n'
src = (Path(sys.argv[1]) / 'src/client/write.c').read_text()
at = src.index(call)
end = src.index('    return rc;\n', at)
sub('src/client/write.c', src[at:end], '''    extern __thread unsigned a11g_overlays;
    struct timespec a0, a1;
    a11g_overlays = 0;
    clock_gettime(CLOCK_MONOTONIC, &a0);
''' + src[at:end] + '''    clock_gettime(CLOCK_MONOTONIC, &a1);
    if (getenv("A11G_COST")) {
        FILE *af = fopen(getenv("A11G_COST"), "a");
        if (af) {
            fprintf(af, "%lld %u\\n", (a1.tv_sec - a0.tv_sec) * 1000000000ll + a1.tv_nsec - a0.tv_nsec, a11g_overlays);
            fclose(af);
        }
    }
''')
print('cost probe applied')
