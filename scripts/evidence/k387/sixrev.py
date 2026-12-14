#!/usr/bin/env python3
"""K395 sixcut reversed (scratch): members 2 and 3 are starved first, then member 1 restarts, so no link from member 1
to them can have been opened while they accepted. Writes tests/test_k106_sixrev.py from the tree's own
test_k106_accept_starved.py; run it as `python3 tests/test_k106_sixrev.py sixcut`."""
from pathlib import Path

s = Path('tests/test_k106_accept_starved.py').read_text()


def rep(old, new):
    global s
    assert s.count(old) == 1, (old, s.count(old))
    s = s.replace(old, new)


rep('''            if CUT:
                c.stop(1)
                c.restart(1, extra_env=shimmed(1), quota='4G')
                c.wait_members((1,), len(IDS), timeout=120)
                if os.environ.get('K395_CONTROL'):  # the control: same restart, but member 1 has sent to member 2; must pass
                    k.place_leaders(c, 1, groups=(0,))
                k.place_leaders(c, 3)
''', '')
rep('''                for i in ids:
                    poke(i, 3, True)
                if reach:''', '''                for i in ids:
                    poke(i, 3, True)
                if CUT:  # reversed: the restart comes after the starve
                    c.stop(1)
                    c.restart(1, extra_env=shimmed(1), quota='4G')
                    print('K106 accept starved: sixrev: member 1 restarted with members 2 and 3 starved', flush=True)
                if reach:''')
Path('tests/test_k106_sixrev.py').write_text(s)
print('sixrev test written')
