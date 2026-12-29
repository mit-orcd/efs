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
    ('declares', r"b'EFSP'\s*\+\s*struct\.pack\('=IQQ',\s*(\d+),\s*[02],\s*0\)"),
    ('declares', r"pack\('@4sIQQ',\s*b'EFSP',\s*(\d+),\s*[02],\s*0\)"),
    ('expects a declaration of', r"b'EFSP' and struct\.unpack\('=IQQ',\s*hello\[5:\]\)\s*==\s*\((\d+),\s*[02],\s*0\)"),
    ('expects a declaration of', r"b'EFSP' and _st\.unpack\('<I', body\[4:8\]\)\[0\] == (\d+)"),
    ('names the version', r"(?m)^(?:PROTOCOL|VERSION) = (\d+)\s+# EFS_PROTOCOL_VERSION"),
)
# replies, and the default of a declaring helper: looked for only beside a declaration or in the live harness
ANSWERED = (
    ('expects reply version', r"struct\.unpack\('=iI',\s*[a-z_]+\[[0-9:]+\]\)\s*==\s*\(0,\s*(\d+)\)"),
    ('expects reply version', r"assert served==(\d+)"),
    ('declares by default', r"def connect\(i,version=(\d+)\)"),
    ('replies version', r"reply=struct\.pack\('=iI',0,(\d+)\)"),
    ('replies version', r"_st\.pack\('<iIQ', 0 if good else -7, (\d+), 0\)"),
)
bad, seen = [], 0
files = list((root/'tests').rglob('*.py')) + list((root/'scripts').rglob('*'))
for p in sorted(files):
    if not p.is_file() or p == Path(__file__).resolve(): continue
    t = p.read_text(errors='replace')
    name = p.relative_to(root)
    magic = "b'EFSP'" in t
    if magic and "struct.pack('=IQQ', VERSION," in t:
        assert re.search(r'^VERSION = (\d+)\s+# EFS_PROTOCOL_VERSION', t, re.M), (
            f'{name}: mark the symbolic VERSION used in a declaration for comparison to the header')
    patterns = DECLARED + (ANSWERED if magic or name.parts[:2] == ('tests', 'live') else ())
    here = 0
    for what, pattern in patterns:
        for m in re.finditer(pattern, t):
            here += 1
            if int(m.group(1)) != ver: bad.append(f'{name}: {what} {m.group(1)}')
    # The qualification mock uses the real helper's constant, checked against
    # the header before starting either fake daemon. Recognize both symbolic
    # sites only with that guard; unknown declarations remain failures.
    if name.as_posix() == 'tests/test_qualify_driver.py':
        guard = "assert wire_version and H.PROTOCOL == int(wire_version[1])"
        header = "(root / 'include/efs/protocol.h').read_text(), re.M)"
        declaration = "b'EFSP' and _st.unpack('<I', body[4:8])[0] == H.PROTOCOL"
        reply = "_st.pack('<iIQ', 0 if good else -7, H.PROTOCOL, 0)"
        helper = (root / 'scripts/stage2_helpers.py').read_text()
        helper_version = re.search(r'^PROTOCOL = (\d+)\s+# EFS_PROTOCOL_VERSION', helper, re.M)
        guarded = (header in t and guard in t and declaration in t and reply in t
                   and t.index(header) < t.index(guard) < t.index('def fake_daemon(')
                   and helper_version and int(helper_version[1]) == ver)
        if guarded:
            here += 2
        else:
            bad.append(f'{name}: mock declaration/reply must use the header-checked helper version')
    # K398: the declaration carries the cluster, so its frame is 1 + 24 bytes.
    if magic and re.search(r"'>IB',\s*17,\s*165", t): bad.append(f'{name}: the declaration frame length is 25, not 17')
    if magic and not here: bad.append(f"{name}: writes b'EFSP' in a form this test does not read")
    seen += here
assert seen, 'no hand-built declarations found; update the patterns'
assert not bad, f'protocol {ver}: ' + '; '.join(bad)
# K398: the operator bit is said by efs-mgmt and the harnesses, each in its own main(); never by the mount.
admin = sorted(str(f.relative_to(root)) for f in (root/'src').rglob('*.c')
               if re.search(r'efs_declare_admin\(\)|EFS_HELLO_F_ADMIN', f.read_text()))
assert admin == ['src/common/protocol.c', 'src/mgmt/efs_mgmt.c'], f'the operator declaration is said in {admin}'
print(f'hand-built declarations: {seen} sites on protocol {ver} PASS')
