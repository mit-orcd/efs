#!/usr/bin/env python3
"""K171: two measurements, each a variant of tests/test_k171_halted_leader_abandon.py run in a copy of this tree.

    halted_leader_variants.py quorum-back|no-cut

quorum-back  members 2 and 3 are resumed 31 s into the failing write() and the leader is never stopped: prints how long
             after write() began the owed abandon was seen answered, and how many of its calls sent nothing.
no-cut       efs-fuse is rebuilt with the reply-wait cut switched off, a stand-in for a transport without it, then the
             test runs unchanged (its K171H_CONTROL and K171H_QUIET pass through).

Needs a built tree (`make tests/faults/efsd efs-fuse efs-mgmt`), /dev/fuse and fusermount3; about a minute, and the
rebuild. Prints what the run printed and exits 0: a measurement, not a gate."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[3]
TEST = 'tests/test_k171_halted_leader_abandon.py'
VARIANTS = {
    'quorum-back': (None, [
        (TEST, '    signal_members(signal.SIGSTOP, 2, 3)\n',
         '    signal_members(signal.SIGSTOP, 2, 3)\n'
         '    threading.Timer(31, signal_members, (signal.SIGCONT, 2, 3)).start()\n'),
        (TEST, '    signal_members(signal.SIGSTOP, 1)\n',
         "    A.wait_log(r'append-abandon-answered', timeout=30)\n"
         "    seen = time.monotonic() - began\n"
         "    idle = len(re.findall(r'retry-stop type=71 attempts=0 ', A.text()))\n"
         "    print(f'quorum back at 31 s: answered seen {seen:.1f} s after write() began; '\n"
         "          f'{idle} abandon calls sent nothing', flush=True)\n"
         "    os.close(a)\n"
         "    A.close()\n"
         "    return []\n"),
    ]),
    'no-cut': ('efs-fuse', [
        ('src/client/node_cache.c', 'if (idx < 0 || !conn || conn->rc || conn->fd < 0)\n        return;\n    pthread',
         'if (1 || idx < 0 || !conn || conn->rc || conn->fd < 0)\n        return;\n    pthread'),
    ]),
}
if len(sys.argv) != 2 or sys.argv[1] not in VARIANTS:
    sys.exit(__doc__)
if not (root / 'efs-fuse').exists() or not os.access('/dev/fuse', os.R_OK | os.W_OK):
    sys.exit('needs a built tree and /dev/fuse')
target, patches = VARIANTS[sys.argv[1]]
with tempfile.TemporaryDirectory(prefix='efs-k171h-var-') as d:
    tree = Path(d) / 'tree'
    shutil.copytree(root, tree, symlinks=True,
                    ignore=shutil.ignore_patterns('.git', 'results', 'docs', 'graphify-out', 'artifacts'))
    for path, old, new in patches:
        text = (tree / path).read_text()
        assert text.count(old) == 1, f'{path}: pattern found {text.count(old)} times'
        (tree / path).write_text(text.replace(old, new))
    if target:
        subprocess.run(['make', '-j8', target], cwd=tree, check=True, stdout=subprocess.DEVNULL)
    r = subprocess.run([sys.executable, TEST], cwd=tree, capture_output=True, text=True, timeout=240)
    print(r.stdout, r.stderr[-3000:], f'rc={r.returncode}', sep='\n')
