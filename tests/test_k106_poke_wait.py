#!/usr/bin/env python3
"""poke(starved=True) of test_k106_accept_starved.py sees a flag that was raised and cleared before its first look
(gate 1.0.1, TSan run 55: up for 40 ms, asked every 0.1 s, "did not happen"). poke() is sliced out and run on a made-up
log. usage: test_k106_poke_wait.py [SOURCE]  (SOURCE: another revision of the test, to see this one fail on it)."""
import ast
import os
import re
import sys
import time
from pathlib import Path

src = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('test_k106_accept_starved.py')).read_text()
fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == 'poke')

SET, CLEARED = 'accept-starved: set (Too many open files)\n', 'accept-starved: cleared (accepted)\n'


def run(log, on_dial, **kw):
    """True when poke() returns, False when its wait gives up."""
    text = [log]

    class Sock:
        def settimeout(self, t):
            pass

        def connect(self, addr):
            text[0] += on_dial
            on_dial_done[0] = True

        def close(self):
            pass

    on_dial_done = [False]

    def wait(cond, what, timeout):
        if not cond():
            raise AssertionError(what)

    ns = {'socket': type('S', (), {'socket': Sock}), 'os': os, 'time': time, 'math': __import__('math'), 'wait': wait, 'c': type('C', (), {'ports': {3: 1}}),
          'count': lambda i, pat: len(re.findall(pat, text[0]))}
    exec(compile(ast.Module([fn], []), 'poke', 'exec'), ns)
    try:
        ns['poke'](3, 1, True, **(kw if 'since' in [x.arg for x in fn.args.args] else {}))  # the old form takes none
    except AssertionError:
        return False
    return True


assert run(SET + CLEARED, SET + CLEARED, since=1), 'raised and cleared by the dial: missed'
assert run(SET + CLEARED, SET), 'raised by the dial and still up'
assert run(SET, ''), 'already up before the dial'
assert not run(SET + CLEARED, '', since=1), 'an old, cleared flag is not this dial\'s'
assert not run(SET + CLEARED, SET + CLEARED), 'with a flag file the wait asks only whether it is up'
assert run(SET + CLEARED, '', since=0), 'raised and cleared before the dial, counted from before the cause'

# The prlimit step's own two waits, run as written: lines of earlier scenarios are not this limit's.
block = next(n.body for n in ast.walk(ast.parse(src)) if isinstance(n, ast.If) and ast.unparse(n.test) == "s == 'prlimit'")


def prlimit(on_dial):
    """None when the step passes, else the name of the wait that gave up. The log starts with an earlier scenario's lines."""
    text = [SET + CLEARED]

    def poke(*a):
        text[0] += on_dial

    def wait(cond, what, timeout=20):
        if not cond():
            raise AssertionError(what)

    proc = type('P', (), {'pid': 1})
    ns = {'c': type('C', (), {'procs': {3: proc}}), 'os': type('O', (), {'environ': {}, 'listdir': staticmethod(lambda d: ['0'])}),
          'resource': type('R', (), {'RLIMIT_NOFILE': 7, 'prlimit': staticmethod(lambda *a: (9, 9))}),
          'poke': poke, 'wait': wait, 'count': lambda i, pat: len(re.findall(pat, text[0])), 're': re,
          'leaders': lambda *a: {0: 1, 2: 1}, 'nid3': 3, 'time': time, 'k': type('K', (), {'SLOW': 1}), 'print': lambda *a, **k: None}
    try:
        exec(compile(ast.Module(block, []), 'prlimit', 'exec'), ns)
    except AssertionError as e:
        return str(e)
    return None


HANDED = ''.join(f'group={g} accept-starved: leadership handed to member 1\n' for g in (0, 2))
assert prlimit(SET + HANDED + CLEARED) is None, prlimit(SET + HANDED + CLEARED)
assert prlimit('') == 'the real EMFILE raising the flag', ('the limit raised nothing', prlimit(''))
assert prlimit(SET + HANDED) == 'the flag clearing after the limit was restored', ('raised and never cleared', prlimit(SET + HANDED))
assert 'without a hand-over' in prlimit(SET + CLEARED), ('leaders moved with no hand-over line', prlimit(SET + CLEARED))
print('K106 poke wait: a flag shorter than the poll is seen; lines of earlier scenarios are not taken: PASS')
