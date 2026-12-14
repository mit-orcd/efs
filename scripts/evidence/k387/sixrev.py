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
# The writers' mount is on member 4, which is not restarted, and the cell judges only their calls: no hand-over wait and
# no leader assertion. SIXREV_CONTROL=1: the same restart with nobody starved.
rep("wr = Writers(reach[0] if reach else 1) if", "wr = Writers(4 if CUT else reach[0] if reach else 1) if")
rep("""                if reach:
                    wait(lambda: total(r'leadership handed to member') - h0 >= 2, 'a first hand-over')
""", "")
rep("""                    want = {0: c.node_id(3), 2: c.node_id(3)} if s == 'one_healthy' else {0: c.node_id(1), 2: c.node_id(4)}
                    assert lead == want, f'leaders while starved {lead}, wanted {want}'
""", """                    print(f'K106 accept starved: sixrev: leaders {lead}', flush=True)
""")
rep("""            reach = {'one_healthy': (3,), 'six': (1, 4)}.get(s)""", """            if CUT and os.environ.get('SIXREV_CONTROL'):
                ids = ()
            reach = {'one_healthy': (3,), 'six': (1, 4)}.get(s)""")
Path('tests/test_k106_sixrev.py').write_text(s)
print('sixrev test written')
