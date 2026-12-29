#!/usr/bin/env python3
"""K668: the product's decision to read() from a kept view (src/client/read.c read_view_kept), cut out of the source.

Every condition alone turns the answer off, so a build without it fails here. K668_DROP=NAME compiles the function
with that condition removed, to see its red."""
import os, re, subprocess, sys, tempfile
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / 'src/client/read.c').read_text()
CLAUSES = {'size': 'size && right', 'right': 'right && ', 'ino': 'k->ino == ino && ', 'range': 'off + size <= k->size && ',
           'open': 'k->opened == opened && ', 'unsaved': '!unsaved &&', 'epoch': 'newest <= k->epoch && ',
           'held': ' && held'}

known = re.search(r'static struct read_known \{.*?\} read_known\[READ_KNOWN_SLOTS\];', SRC, re.S).group(0)
kept = re.search(r'static int read_view_kept\(.*?\n}\n', SRC, re.S).group(0)
if os.environ.get('K668_DROP'):
    clause = CLAUSES[os.environ['K668_DROP']]
    assert kept.count(clause) == 1, clause
    kept = kept.replace(clause, 'right' if clause == CLAUSES['size'] else '')

PROGRAM = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#define READ_KNOWN_SLOTS 4
typedef uint64_t efs_ino_t;
''' + known + '\n' + kept + r'''
int main(void)
{
    struct read_known k = {.ino = 7, .opened = 100, .epoch = 3, .size = 4096};
    int bad = 0;
#define IS(want, name, ...) if (read_view_kept(__VA_ARGS__) != (want)) { printf("FAIL: %s\n", name); bad = 1; }
    IS(1, "all hold", &k, 7, 0, 4096, 1, 100, 0, 3, 1)
    IS(0, "size", &k, 7, 0, 0, 1, 100, 0, 3, 1)
    IS(0, "right", &k, 7, 0, 4096, 0, 100, 0, 3, 1)
    IS(0, "ino", &k, 8, 0, 4096, 1, 100, 0, 3, 1)
    IS(0, "range", &k, 7, 1, 4096, 1, 100, 0, 3, 1)
    IS(0, "open", &k, 7, 0, 4096, 1, 101, 0, 3, 1)
    IS(0, "unsaved", &k, 7, 0, 4096, 1, 100, 1, 3, 1)
    IS(0, "epoch", &k, 7, 0, 4096, 1, 100, 0, 4, 1)
    IS(0, "held", &k, 7, 0, 4096, 1, 100, 0, 3, 0)
    if (!bad)
        puts("PASS: K668 kept view: each condition alone turns it off");
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    c = Path(d, 't.c')
    c.write_text(PROGRAM)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wno-unused-variable', '-o', f'{d}/t', str(c)], check=True)
    sys.exit(subprocess.run([f'{d}/t']).returncode)
