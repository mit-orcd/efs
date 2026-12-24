#!/usr/bin/env python3
"""K474: the rule at EFS_CHUNK_BASE_UNCOND, checked by grep over write.c.

An UNCOND store sends the entry's whole image with no merge, so every line that gives an entry (or a flush's snapshot)
that base must rest on a whole-chunk image, and says which on the line itself: "UNCOND-OK: <why>". argv[1]: another
write.c."""
from pathlib import Path
import re
import sys

root = Path(__file__).resolve().parents[1]
text = Path(sys.argv[1] if len(sys.argv) > 1 else root / 'src/client/write.c').read_text()
# an assignment or initialiser of UNCOND; comparisons (==, !=, >=, <=) are reads
set_it = re.compile(r'(?<![=!<>])=\s*EFS_CHUNK_BASE_UNCOND\b|\?\s*EFS_CHUNK_BASE_UNCOND\b')
lines = [(n, l.strip()) for n, l in enumerate(text.split('\n'), 1) if set_it.search(l)]
bare = [(n, l) for n, l in lines if 'UNCOND-OK:' not in l]
for n, l in bare:
    print('write.c:%d: %s' % (n, l))
ok = not bare and len(lines) == 4
print('K474 uncond rule: %d lines set UNCOND, %d say no why: %s' % (len(lines), len(bare), 'PASS' if ok else 'FAIL'))
sys.exit(not ok)
