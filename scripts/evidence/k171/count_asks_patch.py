#!/usr/bin/env python3
"""count_asks_patch.py [--slots N] [--no-slot-ask]: run at the root of a THROWAWAY copy of the tree, never of a
checkout to commit. Then build and run a script with K171_FIRES=<file>: the client appends one word per event.

idle-ask (a REPORT asked because a file's last upload ended or one landed), reclaim-ask (the same ask made inside the
reclaim flush, under the cache locks), missed-ask and missed-ask-whole (a slot release asking for a file, or for the
whole set, after a REPORT found no slot), window-closed (a PUT window removed).
--slots N: N REPORT slots instead of 64, to make a mounted run fill them. --no-slot-ask: the release asks nobody (the
control: the tree before that change, for this one path).
"""
import sys
from pathlib import Path

argv = sys.argv[1:]
slots = int(argv[argv.index('--slots') + 1]) if '--slots' in argv else 0


def sub(path, old, new):
    p = Path(path)
    t = p.read_text()
    assert t.count(old) == 1, (path, old)
    p.write_text(t.replace(old, new))


W = 'src/client/write.c'
LOG = ('static void k171_fire(const char *what) { const char *p = getenv("K171_FIRES"); '
       'FILE *f = p ? fopen(p, "a") : NULL; if (f) { fprintf(f, "%s\\n", what); fclose(f); } }\n')
sub(W, '#define PUB_SLOTS 64\n', LOG + f'#define PUB_SLOTS {slots or 64}\n')
sub(W, 'meta_flush_queue(0, 10);\n', 'k171_fire("missed-ask-whole"), meta_flush_queue(0, 10);\n')
sub(W, '            meta_flush_queue(ino, 10);\n            return;',
    '            k171_fire("missed-ask"), meta_flush_queue(ino, 10);\n            return;')
sub(W, '    if (ask)\n        meta_flush_enqueue(ino);\n}',
    '    if (ask) {\n        k171_fire("idle-ask");\n        meta_flush_enqueue(ino);\n    }\n}')
sub(W, '        if (g_client.meta_flush_started && !put_win_busy(ino))\n            meta_flush_queue(ino, 10);\n',
    '        if (g_client.meta_flush_started && !put_win_busy(ino)) {\n            k171_fire("reclaim-ask");\n'
    '            meta_flush_queue(ino, 10);\n        }\n')
if '--no-slot-ask' in argv:
    sub(W, 'pub_ask_missed_locked();\n', '(void)pub_ask_missed_locked;\n')
P = 'src/client/put_window.c'
sub(P, '        efs_watch_drop(&w->watch); /* before the closer can leave its scope */\n',
    '        efs_watch_drop(&w->watch); /* before the closer can leave its scope */\n'
    '        { const char *p = getenv("K171_FIRES"); FILE *f = p ? fopen(p, "a") : NULL; '
    'if (f) { fputs("window-closed\\n", f); fclose(f); } }\n')
t = Path(P).read_text()
if '#include <stdio.h>' not in t:
    Path(P).write_text('#include <stdio.h>\n#include <stdlib.h>\n' + t)
print('patched: slots', slots or 64, 'slot ask', 'removed' if '--no-slot-ask' in argv else 'kept')
