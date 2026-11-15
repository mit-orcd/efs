#!/usr/bin/env python3
"""Two-second owned sleep-only capability probe, with twelve gated threads."""
import argparse
import json
from pathlib import Path
import threading
import time
from stage_a_gate import TaskGate

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--ready',required=True);p.add_argument('--go',required=True);p.add_argument('--nonce',required=True)
a=p.parse_args();stop=threading.Event();counts=[0]*12

def worker(w):
    while not stop.is_set() and time.monotonic()<end:
        time.sleep(.005);counts[w]+=1

gate=TaskGate([(worker,w,f'probe-{w}') for w in range(12)],a.ready,a.go,a.nonce,Path(__file__))
try:
    gate.arm();begin=time.monotonic();end=begin+2
    print(json.dumps(dict(event='identity',monotonic=begin,unix=time.time())),flush=True)
    gate.release()
    for t in gate.threads:t.join(timeout=4)
    if any(t.is_alive() for t in gate.threads):raise TimeoutError('probe worker remains')
    print(json.dumps(dict(event='complete',counts=counts)),flush=True)
finally:
    stop.set();gate.abort()
