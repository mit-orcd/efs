#!/usr/bin/env python3
"""K199: make every member of a build log how long it took to apply each RESOLVE entry (a measurement build only).

usage: apply_time.py TREE      patches TREE/src/server/raft_host.c in place; then rebuild TREE/tests/faults/efsd,
run deep_rename.py in TREE with EFS_RAFT_OBS=1 K199_TIMES=1, and discard TREE. The same patch applies to the tree
before the change.
"""
from pathlib import Path
import sys

AT = '        h->obs_apply_cycle_us += elapsed;\n'
LINE = '''        if (cmd[0] == EFS_MD_CMD_RESOLVE || (cmd[0] == EFS_MD_CMD_TXN_BATCH && cmd[1] == EFS_MD_CMD_RESOLVE))
            fprintf(stderr, "k199-apply len=%u us=%llu\\n", clen, (unsigned long long)elapsed); /* sync: measurement build */
'''
path = Path(sys.argv[1]) / 'src/server/raft_host.c'
text = path.read_text()
assert text.count(AT) == 1 and LINE not in text
path.write_text(text.replace(AT, AT + LINE))
