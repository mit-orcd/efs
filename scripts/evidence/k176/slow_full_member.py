"""K176: tests/test_b_geometry.py's full phase with member 3 answering PUTs late once the fill is under way, so that a
resend to the full member is unanswered when the caller's 30 s deadline passes.

Usage, at the root of a tree built with `make all tests/faults/efsd`:
    EFS_B_PHASES=full TMPDIR=<dir> python3 scripts/evidence/k176/slow_full_member.py [delay-ms, default 300]
FAIL "a full member caused a degraded acknowledgement" is the defect; PASS is the test's own verdict.
"""
import os
import sys
from pathlib import Path

test = Path.cwd() / 'tests' / 'test_b_geometry.py'
source = test.read_text()
delay = int(sys.argv[1]) if len(sys.argv) > 1 else 300


def replace(old, new):
    global source
    assert source.count(old) == 1, old
    source = source.replace(old, new)


replace("    f.start(3, join=1, quota='16M')\n",
        "    slow = f.dir / 'slow3'\n"
        "    f.start(3, join=1, quota='16M', extra_env={'EFS_FAULT_DEST_FILE': str(slow)})\n")
# 20 of about 32 MiB stored: every later PUT answer of member 3, its refusals included, takes `delay` ms.
replace("        k += 1\n    assert enospc is not None",
        "        k += 1\n"
        "        if k == 20:\n"
        f"            slow.write_text('slow:{delay} put\\n')\n"
        "    assert enospc is not None")
replace("    f.start(4, join=2)\n", "    slow.unlink()\n    f.start(4, join=2)\n")
# A passing run removes its logs: print the errors the full mount logged first.
replace("shutil.rmtree(work, ignore_errors=True)",
        "print('K176 full-mount errors:', sorted(__import__('re').findall(r'efs-fuse [a-z-]+: [^(]+[(]efs_rc=-?[0-9]+[)]',\n"
        "      (work / 'full' / 'mnt-f.log').read_text(errors='replace'))))\n"
        "shutil.rmtree(work, ignore_errors=True)")

sys.path.insert(0, str(test.parent))
sys.argv = [str(test)]
exec(compile(source, str(test), 'exec'), {'__name__': '__main__', '__file__': str(test)})
