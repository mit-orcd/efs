#!/usr/bin/env python3
"""K267: measurement-only prototype of two options, on a SCRATCH probed tree. usage: proto.py TREE (after probe.py)

1. A GET probes the roots starting at the writer's tie-break hash (path_spread_hash % roots), not at root 0.
2. server_frag_pread reads straight into an aligned caller buffer: no second bounce buffer, no copy.
Never apply to a tree you commit; it is not the product fix (no test, no cache removal)."""
import sys
from pathlib import Path

store = Path(sys.argv[1]) / 'src/server/store.c'


def sub(old, new):
    text = store.read_text()
    assert text.count(old) == 1, (old, text.count(old))
    store.write_text(text.replace(old, new))


sub('            for (uint32_t ri = 0; ri < n; ri++) {\n                fragment_path_at(s, ri, ex, ino, chunk_index,\n',
    '            uint64_t h = (uint64_t)ino ^ (uint64_t)chunk_index * 0x9E3779B97F4A7C15ULL ^\n'
    '                         (uint64_t)fragment_index * 0xBF58476D1CE4E5B9ULL ^ (uint64_t)s->id * 0x94D049BB133111EBULL;\n'
    '            uint32_t home = (uint32_t)(h ^ (h >> 32)) % n;\n'
    '            for (uint32_t k = 0; k < n; k++) {\n                uint32_t ri = (home + k) % n;\n'
    '                fragment_path_at(s, ri, ex, ino, chunk_index,\n')
sub('    uint8_t *bounce = NULL;\n    int k_rc;\n    K267(K_ALLOC, k_rc = posix_memalign((void **)&bounce, 4096, alloc));\n'
    '    if (k_rc != 0) { errno = ENOMEM; return -1; }\n',
    '    int direct = !((uintptr_t)out & 4095u) && !(len & 4095u) && len;\n'
    '    uint8_t *bounce = direct ? out : NULL;\n    int k_rc = 0;\n'
    '    if (!direct) K267(K_ALLOC, k_rc = posix_memalign((void **)&bounce, 4096, alloc));\n'
    '    if (k_rc != 0) { errno = ENOMEM; return -1; }\n')
sub('        if (n < 0) { int e = errno; free(bounce); errno = e; return -1; }\n',
    '        if (n < 0) { int e = errno; if (!direct) free(bounce); errno = e; return -1; }\n')
sub('    K267(K_COPY1, memcpy(out, bounce, copy));\n    free(bounce);\n',
    '    if (!direct) { K267(K_COPY1, memcpy(out, bounce, copy)); free(bounce); }\n')
print('prototype applied', store)
