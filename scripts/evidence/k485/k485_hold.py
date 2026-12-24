#!/usr/bin/env python3
"""Test-only holds for K485, applied to a scratch tree (argv[1]), never to the source: a REPORT waits while
/tmp/k485hold/report exists; a multi-chunk read() waits, its rows taken, while /tmp/k485hold/read exists."""
import re, sys
from pathlib import Path
tree = Path(sys.argv[1])
HOLD = ('static void k485_hold(const char *name)\n{\n    char p[64], in[64];\n'
        '    snprintf(p, sizeof(p), "/tmp/k485hold/%s", name);\n    snprintf(in, sizeof(in), "%s.in", p);\n'
        '    if (access(p, F_OK))\n        return;\n    FILE *f = fopen(in, "w");\n    if (f) fclose(f);\n'
        '    while (!access(p, F_OK))\n        usleep(1000);\n}\n\n')
def patch(rel, before, call, at_fn_open=False):
    f = tree / rel
    s = f.read_text()
    assert s.count(before) == 1, (rel, before)
    s = s.replace(before, before + call if at_fn_open else call + before)
    at = s.index('\n', s.rindex('#include ', 0, 6000)) + 1
    f.write_text(s[:at] + '#include <unistd.h>\n#include <stdio.h>\n' + HOLD + s[at:])
patch('src/client/read.c', '        get_pool_run(jobs, batch);\n', '        k485_hold("read");\n')
f = tree / 'src/client/inode_rpc.c'
m = re.search(r'^int efs_client_rpc_report_dirty_pub\([^;{]*\)\n\{\n', f.read_text(), re.M)
patch('src/client/inode_rpc.c', m.group(0), '    k485_hold("report");\n', True)
print('patched', tree)
