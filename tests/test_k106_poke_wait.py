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

    ns = {'socket': type('S', (), {'socket': Sock}), 'os': os, 'time': time, 'wait': wait, 'c': type('C', (), {'ports': {3: 1}}),
          'count': lambda i, pat: len(re.findall(pat, text[0]))}
    exec(compile(ast.Module([fn], []), 'poke', 'exec'), ns)
    try:
        ns['poke'](3, 1, True, **kw)
    except AssertionError:
        return False
    return True


assert run(SET + CLEARED, SET + CLEARED), 'raised and cleared by the dial: missed'
assert run(SET + CLEARED, SET), 'raised by the dial and still up'
assert run(SET, ''), 'already up before the dial'
assert not run(SET + CLEARED, ''), 'an old, cleared flag is not this dial\'s'
if 'since' in [a.arg for a in fn.args.args]:
    assert run(SET + CLEARED, '', since=0), 'raised and cleared before the dial, counted from before the cause'
print('K106 poke wait: a flag shorter than the poll is seen, an old one is not taken: PASS')
