#!/usr/bin/env python3
"""K398: the reader of test_k398_reformat.py makes all three of its calls once more after it sees the stop, whichever of
them was waiting when the stop came. Its loop() is cut from that file and run here with a call that waits past the stop.
K398_WRONG=onepass compiles the loop without the extra pass, to see the red."""
import os, re, sys, threading, time
from pathlib import Path

LABELS = ('pread old descriptor', 'fstat old descriptor', 're-open old path')
src = (Path(__file__).resolve().parent / 'test_k398_reformat.py').read_text()
loop_src = re.search(r'^def loop\(reading, path\):\n(?:    .*\n)+', src, re.M)[0]
if os.environ.get('K398_WRONG') == 'onepass':
    old = '    while not last:\n        last = stop.is_set()\n'
    assert loop_src.count(old) == 1
    loop_src = loop_src.replace(old, '    while not stop.is_set():\n')

bad = 0
for waits in LABELS:
    stop, after_stop = threading.Event(), set()

    def call(label, fn):
        if stop.is_set():
            after_stop.add(label)
        elif label == waits:
            stop.set()  # the stop comes while this call waits

    ns = {'stop': stop, 'call': call, 'time': time, 'os': os, 'reopen': None}
    exec(loop_src, ns)
    ns['loop'](None, None)
    missing = [label for label in LABELS if label not in after_stop]
    if missing:
        print(f'FAIL: the stop came while {waits} waited: no later call of {missing}')
        bad = 1
if not bad:
    print('PASS: K398 reader: all three calls begin after the stop, whichever was waiting')
sys.exit(bad)
