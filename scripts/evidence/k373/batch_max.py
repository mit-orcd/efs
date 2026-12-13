#!/usr/bin/env python3
"""K373: the largest item count each batch call of src/meta/meta_apply receives in a test run.

Run in a SCRATCH copy of the tree (it edits the sources):
  batch_max.py rewrite LOG      wraps the count argument of every batch/emit call, writes k373_n.h
  make -i EXTRA_DEFS="-include $PWD/k373_n.h" test
  batch_max.py report LOG       prints "file:line max" per call site, and the sites never reached
Harnesses that compile slices of these sources do not see the header and fail to build: not counted."""
import re, sys
from pathlib import Path

CALL = re.compile(r'\b(meta_write_batch|efs_kv_batch|emit|efs_txn_prepare_excl_batch)\(([^;{}]*?),\s*'
                  r'(?!K373_N)([\w.\->]+(?:\s*\+\s*[\w.\->]+)?)\)(?=\s*[;:?)])')
SOURCES = sorted(Path('src/meta/meta_apply').glob('*.c'))


# meta_write_batch_as() takes the count third, not last.
AS = re.compile(r'\b(meta_write_batch_as\(kv, \w+, )(n(?: \+ plan\.count)?),')


def rewrite(text):
    text = AS.sub(lambda m: f'{m[1]}K373_N({m[2]}),', text)
    return CALL.sub(lambda m: m[0] if 'efs_kv_item' in m[2] else f'{m[1]}({m[2]}, K373_N({m[3]}))', text)


if __name__ == '__main__':
    mode, log = sys.argv[1], Path(sys.argv[2]).resolve()
    if mode == 'rewrite':
        assert rewrite('return emit(ctx,items,n);') == 'return emit(ctx,items, K373_N(n));'
        for p in SOURCES:
            p.write_text(rewrite(p.read_text()))
        Path('k373_n.h').write_text(f'''#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#define K373_N(n) ({{ static unsigned max_; unsigned v_ = (n); if (v_ > max_) {{ max_ = v_; \\
    int fd_ = open("{log}", O_WRONLY | O_APPEND | O_CREAT, 0666); \\
    if (fd_ >= 0) {{ dprintf(fd_, "%s:%d %u\\n", __FILE__, __LINE__, v_); close(fd_); }} }} v_; }})
''')
    else:
        top = {}
        for line in log.read_text().splitlines():
            site, n = line.rsplit(' ', 1)
            top[site] = max(top.get(site, 0), int(n))
        for p in SOURCES:
            for i, text in enumerate(p.read_text().splitlines(), 1):
                if 'K373_N(' in text:
                    print(f'{p}:{i} {top.get(f"{p}:{i}", "never")}')
