#!/usr/bin/env python3
"""Reject ambiguous command tags before independent branch protocols are merged."""
import re
from pathlib import Path

def validate(text):
    found = {}
    for name, literal in re.findall(r'^#define\s+(EFS_MD_(?:CMD|REQ)_\w+)\s+(\S+)', text, re.M):
        assert re.fullmatch(r'[0-9]+', literal), (name, 'explicit numeric tag required', literal)
        tag = int(literal)
        assert 1 <= tag <= 255, (name, 'tag outside one-byte command namespace', tag)
        assert tag not in found, ('command tag collision', tag, found.get(tag), name)
        found[tag] = name
    assert found, 'no command tags checked'
    return found

header = (Path(__file__).resolve().parents[1] / 'include/efs/meta_cmd.h').read_text()
current = validate(header)
# Retired feature tags stay reserved: no live tag may land inside 45-51/55-57.
bounds = {name: tag for tag, name in current.items() if 'RESERVED' in name}
assert bounds == {'EFS_MD_CMD_RESERVED_MIN': 45, 'EFS_MD_CMD_RESERVED_MAX': 51,
                  'EFS_MD_CMD_RESERVED2_MIN': 55, 'EFS_MD_CMD_RESERVED2_MAX': 57}, bounds
for tag, name in current.items():
    assert 'RESERVED' in name or not (45 <= tag <= 51 or 55 <= tag <= 57), ('reserved tag reused', tag, name)
# Single retired tags are refused by EFS_MD_CMD_IS_RETIRED and stay unnamed.
retired = re.search(r'#define EFS_MD_CMD_IS_RETIRED\(c\) \\\n(.*)\n', header).group(1)
assert sorted(map(int, re.findall(r'== (\d+)', retired))) == [16, 17, 20, 21, 22, 32, 33, 34], retired
assert 'EFS_MD_CMD_IS_RETIRED(c)' in header.split('#define EFS_MD_CMD_IS_RESERVED(c)')[1].split('\n\n')[0]
for tag in (16, 17, 20, 21, 22, 32, 33, 34):
    assert tag not in current, ('retired tag reused', tag, current[tag])
# Reserved commands may coexist with this completion command.
assert current[52] == 'EFS_MD_CMD_APPEND_CATCHUP'
coexist = header if 45 in current else header + '\n#define EFS_MD_CMD_RESERVED_MIN 45\n'
validate(coexist)
for bad in (coexist.replace('EFS_MD_CMD_APPEND_CATCHUP 52', 'EFS_MD_CMD_APPEND_CATCHUP 45'),
            header + '\n#define EFS_MD_CMD_BAD_WIDTH 256\n'):
    try:
        validate(bad)
    except AssertionError:
        pass
    else:
        raise AssertionError('invalid namespace accepted')
# W140: the applied-command table names every log command and no RPC-only
# request; CFG is host-only (efs_raft_change appends its own entries).
table = re.search(r'#define EFS_MD_CMD_APPLIED\(X\) \\\n((?:.*\\\n)*.*)\n', header).group(1)
applied = set(re.findall(r'X\((\w+)\)', table))
commands = {n[len('EFS_MD_CMD_'):] for n in current.values() if n.startswith('EFS_MD_CMD_') and 'RESERVED' not in n}
assert commands - {'CFG'} == applied, ('EFS_MD_CMD_APPLIED differs from the EFS_MD_CMD_* namespace',
                                       sorted(commands - {'CFG'} - applied), sorted(applied - commands))
assert 'CFG' not in applied, 'CFG is never a log command'
print('metadata command namespace: actual header unique, 45-51/55-57 and retired 17/20/21/22/33/34 stay reserved, applied table covers every log command and no request; reserved/completion collision and byte overflow rejected PASS')
