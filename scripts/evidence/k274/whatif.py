#!/usr/bin/env python3
"""K274 what-if, never committed to src: usage: whatif.py TREE (a scratch copy, with or without probe.py). At flush, a
chunk whose own ranges cover it entirely keeps the row pull and takes its observation from the row, but reads no data."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()


def sub(old, new, n=1):
    global s
    assert s.count(old) == n, (old, s.count(old))
    s = s.replace(old, new)


sub('static int dcache_fetch_merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base,\n',
    'static int dcache_fetch_merge_base(int covered, efs_ino_t ino, uint32_t ci, uint8_t *base,\n')
# before the data read, after the row pull and its absent case
i = s.index('static int dcache_fetch_merge_base(')
j = s.index('        return EFS_OK;\n    }\n', i) + len('        return EFS_OK;\n    }\n')
s = s[:j] + ('    if (covered) {\n'
             '        memset(base, 0, len); /* the caller overlays every byte */\n'
             '        memset(obs, 0, sizeof(*obs));\n'
             '        *have_obs = export_chunk_copy(ino, ci, obs) == 0;\n'
             '        return EFS_OK;\n'
             '    }\n') + s[j:]
COVERED = 'nrange == 1 && !roff[0] && rlen[0] == len, '
sub('int fetch_rc = dcache_fetch_merge_base(', 'int fetch_rc = dcache_fetch_merge_base(' + COVERED)
sub('int rrc = dcache_fetch_merge_base(', 'int rrc = dcache_fetch_merge_base(' + COVERED)
p.write_text(s)
