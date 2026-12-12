#!/usr/bin/env python3
"""K345 step one: add the measurement lines to an exported tree (never commit the result). The same lines on devel
4973fa1dd and on the queue change. Usage: step1_stamps.py TREE"""
import re, sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(path, pattern, repl):
    p = root / path
    text, n = re.subn(pattern, repl, p.read_text(), count=1)
    assert n == 1, (path, pattern)
    p.write_text(text)


def line(fmt, args):
    return 'fprintf(stderr, "%s\\n", %s);' % (fmt, args)


D = 'src/client/efs_fuse/delegation.c'
INO = '(unsigned long long)'
# the watcher's event, taken by the queue or refused
edit(D, r'if \(f && schedule_callback\(f(, 1)?\)\)\n                found = 1;',
     lambda m: 'int took = f && schedule_callback(f%s);\n            %s\n            if (took)\n                found = 1;'
               % (m[1] or '', line('k345 recall-ask ino=%llu taken=%d', INO + 'cursor, took')))
edit(D, r'int closing = !f->handles;\n        int stop = stopping;',
     lambda m: line('k345 dequeue ino=%llu', INO + 'f->ino') + '\n        ' + m[0])
edit(D, r'int answered = !stop && reconcile\(f, 0, closing\) == EFS_OK;',
     lambda m: m[0] + '\n        ' + line('k345 worked ino=%llu ok=%d', INO + 'f->ino, answered'))
edit(D, r'if \(!schedule_callback\(f(, 0)?\)\)\n            file_put\(f\);\n        rc = EFS_OK;',
     lambda m: 'int queued_it = schedule_callback(f%s);\n        %s\n        if (!queued_it)\n            file_put(f);\n'
               '        rc = EFS_OK;' % (m[1] or '', line('k345 created ino=%llu queued=%d', INO + 'ino, queued_it')))
edit(D, r'due->mirror_due = 0;\n    pthread_mutex_unlock\(&mu\);',
     lambda m: m[0] + '\n    ' + line('k345 granted ino=%llu rc=%d', INO + 'ino, rc'))
# the rights change's two commits, by the member that proposes them
S = 'src/server/raft_host.c'
edit(S, r'int rc = host_delegation_step\(h, home \^ 2u, cmd\);',
     lambda m: m[0] + '\n        ' + line('k345 leg op=mirror ino=%llu rc=%d', INO + 'rd64be(cmd + 30), rc'))
edit(S, r'return host_delegation_step\(h, home, cmd\);\n\}',
     lambda m: 'int k345 = host_delegation_step(h, home, cmd);\n    %s\n    return k345;\n}'
               % line('k345 leg op=sync ino=%llu rc=%d', INO + 'rd64be(cmd + 30), k345'))
# keep every run's member and mount logs, and name the stat()ed inode
edit('tests/test_k236_cross_mount.py', r'    shutil\.rmtree\(work\)\n    return 0',
     lambda m: "    if os.environ.get('K345_KEEP'):\n        for log in (work / 'cluster').glob('*.log'):  # a link to the store root: rglob would not follow it\n"
               "            shutil.copy(log, os.environ['K345_KEEP'] + '.' + log.name)\n" + m[0])
edit('scripts/evidence/k236/stat_beside_times.py', r'got = result\.st_size\n',
     lambda m: m[0] + "        print('STATINO %s %d' % (os.path.basename(str(path)), result.st_ino), flush=True)\n")
