#!/usr/bin/env python3
"""K218: python3 busycount.py <tree>: makes the tree's src/meta/txn.c print "K218-COUNT <site>" to stderr at each BUSY
answer of the receipt checks (opid_pending: the refusal and the bound) and of efs_txn_prepare_opid (the 66th entry).
Measurement build only; never committed."""
import re, sys
p = sys.argv[1] + '/src/meta/txn.c'
s = open(p).read()
def tag(text, site):
    rep = 'do{fprintf(stderr,"K218-COUNT %s\\n");return EFS_ERR_BUSY;}while(0);' % site
    return re.sub(r'return\s+EFS_ERR_BUSY;', lambda m: rep, text)
for start, end, site in (('static int opid_pending(', '\n}\n', 'check'), ('int efs_txn_prepare_opid(', '\n}\n', 'prepare66')):
    i = s.index(start); j = s.index(end, i) + len(end)
    s = s[:i] + tag(s[i:j], site) + s[j:]
if '#include <stdio.h>' not in s:
    s = '#include <stdio.h>\n' + s
open(p, 'w').write(s)
