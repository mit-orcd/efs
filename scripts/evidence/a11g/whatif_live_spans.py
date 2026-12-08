#!/usr/bin/env python3
"""A11-G what-if, scratch copy only (apply after probe.py, never commit the result): let the client count only live
spans against the eight-entry chain, as the server already does, instead of counting a fold's zero-length tombstones.
usage: whatif_live_spans.py TREE. Sizes the census; it is not a reviewed fix and no file contents are verified."""
import sys
from pathlib import Path


def sub(name, old, new):
    path = Path(sys.argv[1]) / name
    src = path.read_text()
    if src.count(old) != 1:
        sys.exit('whatif: anchor found %d times: %r' % (src.count(old), old))
    path.write_text(src.replace(old, new))


sub('src/client/write.c', '        if (ce.ndelta >= EFS_CHUNK_DELTA_MAX)\n',
    '''        uint32_t live = 0;
        for (uint32_t i = 0; i < ce.ndelta && i < EFS_CHUNK_DELTA_MAX; ++i)
            live += ce.deltas[i].len != 0;
        if (live >= EFS_CHUNK_DELTA_MAX)
''')
sub('src/meta/metadata.c', '''    ce = &ex->chunks[pos];
    if (ce->ndelta >= EFS_CHUNK_DELTA_MAX)
''', '''    ce = &ex->chunks[pos];
    for (uint32_t i = 0; ce->ndelta >= EFS_CHUNK_DELTA_MAX && i < ce->ndelta; ++i)
        if (!ce->deltas[i].len) {
            memmove(&ce->deltas[i], &ce->deltas[i + 1], (ce->ndelta - i - 1) * sizeof(ce->deltas[0]));
            ce->ndelta--;
            break;
        }
    if (ce->ndelta >= EFS_CHUNK_DELTA_MAX)
''')
print('what-if applied')
