#!/usr/bin/env python3
"""Task FB: scratch variant of tests/test_k41_packer_placement.py with a small
step-2 batch, so placement misses node 6 often enough to observe.

Usage: k41_forced_miss.py TREE FILES MAX_BATCHES OUT [--step1]
  TREE         a built tree holding the committed test (fd50deb31 or later)
  FILES        step-2 files per batch (60 in the real test; 10 packs about one segment)
  MAX_BATCHES  1 reproduces the pre-fix single batch; 4 is the committed fix
  OUT          path of the variant to write inside TREE/tests (it imports k33_daemons)
  --step1      step 1 instead: FILES per batch, and the first batch's probe failures
               are ignored, so a second batch is always written while node 4 is
               stopped and node 6 silent (needs MAX_BATCHES 2 or more)
A run that fails `refused >= 1` reports node 6's probe failures: 0 means
placement never chose node 6. Run it as `python3 OUT` from TREE.
"""
import sys
from pathlib import Path
tree, files, maxb, out = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4])
step1 = sys.argv[5:] == ['--step1']
s = (tree / 'tests/test_k41_packer_placement.py').read_text()
def sub(a, b):
    global s
    assert s.count(a) == 1, f'anchor not found once: {a!r}'
    s = s.replace(a, b)
if step1:
    sub("def batch(m, tag):\n    names = [f'{tag}-{k}' for k in range(BATCH)]\n",
        "def batch(m, tag):\n    names = [f'{tag}-{k}' for k in range(BATCH1 if tag.startswith('down') else BATCH)]\n")
    sub("BATCH = 60", f"BATCH1 = {files}\nBATCH = 60")
    sub("base, BATCH, f'node 4 down, node 6 silent, batch {rounds}')",
        "base, BATCH1, f'node 4 down, node 6 silent, batch {rounds}')")
    sub("        if probes or rounds == 4:\n",
        f"        print(f'forced step 1: batch {{rounds}}, {{probes}} probes ({{time.time() - t0:.0f}} s)', flush=True)\n"
        f"        if (probes and rounds > 1) or rounds == {maxb}:\n")
else:
    sub("        names3 += batch(a, f'refuse{rounds}')\n",
        f"        small = [f'refuse{{rounds}}-{{k}}' for k in range({files})]\n"
        f"        for k, name in enumerate(small): write(a, name, SIZES[k % len(SIZES)])\n"
        f"        names3 += small\n")
    sub("        wait_packed(c, base3, BATCH, f'node 6 refusing, batch {rounds}')\n",
        f"        wait_packed(c, base3, {files}, f'node 6 refusing, batch {{rounds}}')\n")
    sub("        if refused or rounds == 4:\n", f"        if refused or rounds == {maxb}:\n")
out.write_text(s)
print(f'wrote {out}: step {1 if step1 else 2} batch {files} files, at most {maxb} batches')
