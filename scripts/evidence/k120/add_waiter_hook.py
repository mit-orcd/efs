#!/usr/bin/env python3
"""Put the K120 test hook (EFS_FAULT_LOCK_WAITERS_FILE, queue state file) into an older src/server/raft_host.c, so the
same live test can run on a commit that predates it. Usage: add_waiter_hook.py OLD_TREE_ROOT [RAFT_HOST_C_WITH_HOOK]   (edits OLD_TREE_ROOT's file;
the hook text is taken from the second argument, default this tree's raft_host.c). Exit 1 when an anchor is missing."""
import re, sys
from pathlib import Path
here = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[3] / 'src/server/raft_host.c'
text = here.read_text()
a = text.index('/* K120 (test only): EFS_FAULT_LOCK_WAITERS_FILE'); b = text.index('#define lock_wait_publish_locked(h) ((void)(h))\n#endif\n', a)
hook = text[a:b + len('#define lock_wait_publish_locked(h) ((void)(h))\n#endif\n')] + '\n'
p = Path(sys.argv[1]) / 'src/server/raft_host.c'
s = p.read_text()
st = s[s.index('struct host_lock_wait {'):]
st = st[:st.index('\n};')]
if 'seq' not in st or 'refs' not in st or 'joins' not in st:  # a tree before the WAIT identities: no seq, refs, joins
    hook = hook.replace(' seq=%llu refs=%u joins=%llu', '')
    hook = re.sub(r',\s*\(unsigned long long\)w->seq, w->refs,\s*\(unsigned long long\)w->joins\)', ')', hook)
anchor = 'static void lock_wait_unlink_locked('
assert s.count(anchor) == 1
s = s.replace(anchor, hook + anchor)
m = re.search(r'(static void lock_wait_unlink_locked\(.*?\n)(}\n)', s, re.S)
s = s[:m.end(1)] + '    lock_wait_publish_locked(h);\n' + s[m.end(1):]
n = 0
for pat in (r'(    h->wait_tail ?= ?&?w;\n)', ):
    s, k = re.subn(pat, r'\1    lock_wait_publish_locked(h);\n', s); n += k
assert n == 1, 'append anchor'
p.write_text(s)
