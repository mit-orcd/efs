#!/usr/bin/env python3
"""Every Python harness and script that hand-builds a CLIENT_HELLO, or answers one, uses EFS_PROTOCOL_VERSION.

Oct 23: K13 raised the protocol to 5 and updated the declarations, but eight
harnesses still asserted a reply of (0, 4); the expiry fixture on the intel
cluster failed with "declaration refused". Nov 28: protocol 9 left eight
declarations under tests/ (outside tests/live) at 8. A file that writes the
magic b'EFSP' and shows none of the forms below is refused: add its form here.
Fast `make test` group.
"""
from pathlib import Path
import re
root = Path(__file__).resolve().parents[1]
ver = int(re.search(r'#define EFS_PROTOCOL_VERSION (\d+)u', (root/'include/efs/protocol.h').read_text()).group(1))
# (what the number is, pattern with the number as group 1)
DECLARED = (
    ('declares', r"b'EFSP'\s*\+\s*struct\.pack\('=IQ',\s*(\d+),\s*0\)"),
    ('declares', r"pack\('@4sIQ',\s*b'EFSP',\s*(\d+),\s*0\)"),
    ('expects a declaration of', r"b'EFSP' and struct\.unpack\('=IQ',\s*hello\[5:\]\)\s*==\s*\((\d+),\s*0\)"),
    ('expects a declaration of', r"b'EFSP' and _st\.unpack\('<I', body\[4:8\]\)\[0\] == (\d+)"),
    ('names the version', r"(?m)^(?:PROTOCOL|VERSION) = (\d+)\s+# EFS_PROTOCOL_VERSION"),
)
# replies, and the default of a declaring helper: looked for only beside a declaration or in the live harness
ANSWERED = (
    ('expects reply version', r"struct\.unpack\('=iI',\s*[a-z_]+\[[0-9:]+\]\)\s*==\s*\(0,\s*(\d+)\)"),
    ('expects reply version', r"assert served==(\d+)"),
    ('declares by default', r"def connect\(i,version=(\d+)\)"),
    ('replies version', r"reply=struct\.pack\('=iI',0,(\d+)\)"),
    ('replies version', r"_st\.pack\('<iI', 0 if good else -7, (\d+)\)"),
)
bad, seen = [], 0
files = list((root/'tests').rglob('*.py')) + list((root/'scripts').rglob('*'))
for p in sorted(files):
    if not p.is_file() or p == Path(__file__).resolve(): continue
    t = p.read_text(errors='replace')
    name = p.relative_to(root)
    magic = "b'EFSP'" in t
    patterns = DECLARED + (ANSWERED if magic or name.parts[:2] == ('tests', 'live') else ())
    here = 0
    for what, pattern in patterns:
        for m in re.finditer(pattern, t):
            here += 1
            if int(m.group(1)) != ver: bad.append(f'{name}: {what} {m.group(1)}')
    if magic and not here: bad.append(f"{name}: writes b'EFSP' in a form this test does not read")
    seen += here
assert seen, 'no hand-built declarations found; update the patterns'
assert not bad, f'protocol {ver}: ' + '; '.join(bad)
print(f'hand-built declarations: {seen} sites on protocol {ver} PASS')
