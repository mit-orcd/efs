#!/usr/bin/env python3
"""K520: print the source line that refuses a lock request. Run in a throwaway copy of a tree, then rebuild and run
waiters.py --rounds 1; the mount log (w.log) then holds one 'K520 <file>:<line> ...' line per refusal."""
import re
from pathlib import Path


def sub(path, old, tag):
    """Wrap the statement OLD so that taking it prints its line number."""
    s = Path(path).read_text()
    assert s.count(old) >= 1, (path, old)
    line = s[:s.index(old)].count('\n') + 1
    s = s.replace(old, old.replace('return', f'return (fprintf(stderr,"K520 {Path(path).name}:{line} {tag}\\n"),0)?0:', 1), 1)
    Path(path).write_text(s)


o, p = 'src/client/efs_fuse/open.c', 'src/client/efs_fuse/plock_init.c'
sub(o, 'if(count>=EFS_LOCK_CAP)return EFS_ERR_NOLCK;', 'ENOLCK-32-waits-per-file')
sub(o, 'g_open_mu);return EFS_ERR_BUSY;\n    }\n    g_open_wait_nodes++', 'BUSY-16-wait-nodes')
s = Path(o).read_text()
a = 'if(rc==EFS_OK && order)next.order=*order;'
line = s[:s.index(a)].count('\n') + 1
Path(o).write_text(s.replace(a, f'if(rc!=EFS_OK)fprintf(stderr,"K520 open.c:{line} wait_begin rc=%d\\n",rc);\n    ' + a, 1))
s = Path(p).read_text()
m = re.search(r'if \(rc == EFS_ERR_BUSY \|\| rc == EFS_ERR_AGAIN\)\n        return -EAGAIN;', s)
line = s[:m.start()].count('\n') + 2
s = s.replace(m.group(0), m.group(0).replace('return -EAGAIN;', f'return (fprintf(stderr,"K520 plock_init.c:{line} flock-EAGAIN rc=%d\\n",rc),-EAGAIN);'), 1)
a = 'if(efs_client_rpc_past_deadline()){free(n);return efs_rc_to_errno(EFS_ERR_NET);}'
if a in s:
    line = s[:s.index(a)].count('\n') + 1
    s = s.replace(a, a.replace('{free(n);', f'{{fprintf(stderr,"K520 plock_init.c:{line} fcntl-EIO-deadline\\n");free(n);'), 1)
Path(p).write_text(s)
print('marked')
