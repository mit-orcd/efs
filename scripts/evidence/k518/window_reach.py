#!/usr/bin/env python3
"""Did a K518 frozen-cell run reach the state the old code failed in? From the cell's call log (ops.jsonl).

usage: window_reach.py OPS.jsonl... | --self-check
A call is counted when it needs an operation number while the mount is already a window (16) ahead of its oldest
unanswered call, and that call stays unanswered for more than 1 s more: there the old code gave the second up and failed.
From the log: call c starts while an older call o runs, at least 16 numbered calls started between them, and o ends more
than 1 s after c starts. Only call kinds that each take a number from opid_begin() are numbered, one each; a call that
takes more than one is counted once, so the count can only be low. Prints "K518 reach: counted=N ok=N failed=N"."""
import bisect, json, sys

WINDOW, WAIT = 16, 1.0
NUMBERED = {'create', 'truncate', 'utimensat', 'setxattr', 'chmod', 'chown', 'F_SETLK', 'F_UNLCK'}


def counted(ops):
    """ops: (thread, op, start, duration, errno). The counted calls."""
    num = sorted((o for o in ops if o[1] in NUMBERED), key=lambda o: o[2])
    starts = [o[2] for o in num]
    long = []            # older calls running over WAIT: (start, end, index)
    out = []
    for i, c in enumerate(num):
        long = [o for o in long if o[1] - c[2] > WAIT]
        if any(i - o[2] - 1 >= WINDOW for o in long):
            out.append(c)
        if c[3] > WAIT:
            long.append((starts[i], c[2] + c[3], i))
    return out


def self_check():
    def run(n, old_dur, last_at=1.0):
        ops = [(0, 'chmod', 0.0, old_dur, 0)] + [(1, 'chmod', 0.01 * (k + 1), 0.001, 0) for k in range(n)]
        return len(counted(ops + [(2, 'chmod', last_at, 0.001, 0)]))
    assert run(16, 5.0) == 1               # 16 others since the oldest, which runs on 4 s
    assert run(15, 5.0) == 0               # one short of the window
    assert run(16, 1.9) == 0               # the oldest ends within 1 s
    assert run(16, 5.0, last_at=4.5) == 0
    assert len(counted([(0, 'write', 0.0, 9.0, 0)] + [(1, 'write', 0.1, 0.0, 0)] * 40)) == 0   # takes no number
    print('SELF-CHECK PASS')
    return 0


def main(paths):
    hit = []
    for p in paths:
        hit += counted([json.loads(line) for line in open(p)])
    failed = sum(bool(o[4]) for o in hit)
    print(f'K518 reach: counted={len(hit)} ok={len(hit) - failed} failed={failed}')
    return 0


if __name__ == '__main__':
    sys.exit(self_check() if sys.argv[1:] == ['--self-check'] else main(sys.argv[1:]))
