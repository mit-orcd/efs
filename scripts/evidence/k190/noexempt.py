#!/usr/bin/env python3
# Experiment only, on a copy: remove the two open-reservation exemptions and log each ordered file that has one.
import sys
from pathlib import Path
p = Path(sys.argv[1], 'src/server/raft_host.c'); s = p.read_text()
def rep(a, b):
    global s
    assert s.count(a) == 1, (a, s.count(a)); s = s.replace(a, b)
rep('''        if (open)
            continue;
        for (; u; u = u->next)
            for (uint32_t i = 0; u->ino == ino && i < u->n; i++)''', '''        for (; u; u = u->next)
            for (uint32_t i = 0; u->ino == ino && i < u->n; i++)''')
rep('''        for (k = i; rc == EFS_OK && !open && k < j; k++) {''', '''        if (rc == EFS_OK && open)
            fprintf(stderr, "k190 self-ordered ino=%llu open=%u cmds=%u\\n",
                    (unsigned long long)v[i].u->ino, open, cmds);
        for (k = i; rc == EFS_OK && k < j; k++) {''')
p.write_text(s); print('patched')
