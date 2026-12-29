"""No two EFS_ERR_ names share a value: two branches can each add a code and git merges the two lines cleanly."""
import re
from pathlib import Path

text = (Path(__file__).resolve().parents[1] / 'include/efs/common.h').read_text()
defs = re.findall(r'^#define\s+(EFS_ERR_\w+)\s+(.*?)\s*(?:/\*.*)?$', text, re.M)
assert len(defs) > 20, 'the codes are no longer #defines in common.h: read them where they are'
values = {}
for name, value in defs:
    assert re.fullmatch(r'-\d+', value), '%s is not a plain negative number: %r' % (name, value)
    values.setdefault(value, []).append(name)
shared = {v: n for v, n in values.items() if len(n) > 1}
assert not shared, 'error values used by more than one name: %s' % shared
print('error values: %d names, all distinct PASS' % len(defs))
