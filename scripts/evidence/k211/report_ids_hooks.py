#!/usr/bin/env python3
"""K211 measurement only, never committed to src/: every mount logs each "aborted" REPORT answer with its running count
within that one report_dirty_ino_run() call (a replay does not restart this count). limit_a.py prints the counts of a
build that has the line. usage: report_ids_hooks.py TREE, then make efs-fuse."""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/client/write.c'
text = path.read_text()


def after(anchor, new):
    global text
    assert text.count(anchor) == 1, anchor
    text = text.replace(anchor, anchor + new)


after('    uint32_t nstreaks = 0, nstuck = 0, naborted = 0; /* K211: aborted answers, for a sync caller since the last '
      'replay */\n', '    uint32_t k211_ids = 0;\n')
after('            naborted++;\n', '''            fprintf(stderr, "k211-report-ids n=%u sync=%d\\n", ++k211_ids, sync);
''')
path.write_text(text)
