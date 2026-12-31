#!/usr/bin/env python3
"""K638 manual count. Build libefs.a, use --baseline for the initial spread.
Run both local-name paths through their pre-proposal name checks, then inject
commits between parent capture and the use of the dentry.
"""
import subprocess
import sys
import tempfile
from pathlib import Path
from sanitize_env import cflags, libefs

root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/raft_host.c').read_text()
a = s.index('static void host_lookup_once(')
b = s.index('\n}', a) + 2
c = s.index('static void host_create_ex(')
d = s.index('    if(rc==EFS_OK && births)', c)
# Stop the retained path at the last name check before proposal. Only its
# authority reads are compared. An observed replay returns before that point.
with tempfile.TemporaryDirectory() as tmp:
    Path(tmp, 'names.h').write_text(s[a:b] + '\n' + s[c:d] +
        '    set_inode_rc(out, rc, hint);\n}\n')
    exe = Path(tmp, 'names')
    if sys.platform == 'darwin':
        # Local, non-daemon unit. Link just the metadata and KV objects.
        libs = ['-Wl,-dead_strip', *sorted(Path(sys.argv[1]).glob('*.o'))]
        del sys.argv[1]
    else:
        libs = [*cflags(), libefs(), '-lpthread', '-lm', '-ldl', '-libverbs']
    subprocess.run(['cc', '-O2', '-std=gnu11', '-D_GNU_SOURCE', '-Iinclude', '-Ideps/blake3',
                    '-I' + tmp, 'tests/k638_names.c', *libs,
                    '-o', exe], cwd=root, check=True)
    sys.exit(subprocess.call([exe, *sys.argv[1:]]))
