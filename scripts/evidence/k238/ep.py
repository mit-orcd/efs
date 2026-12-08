#!/usr/bin/env python3
"""ep.py STATUS_FILE NODE: the ip:port of node NODE in `efs-mgmt status` output."""
import re
import sys

text = open(sys.argv[1]).read()
for line in text.splitlines():
    m = re.search(r'\b(\d+\.\d+\.\d+\.\d+):(\d+)', line)
    if m and re.match(r'\s*(node\s+)?%s\b' % sys.argv[2], line):
        print(m[1] + ':' + m[2])
        break
else:
    sys.exit('no endpoint for node ' + sys.argv[2])
