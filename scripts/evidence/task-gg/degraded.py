"""Degraded stripes of a run (two of three fragments durable). The group leaders' counters are the count: marks still
pending + rebuilt + retired since the members started. A mount reports them in two forms (the PUT's acknowledgement
line, capped at 100/s with a summary the last second may never print, and the COMMIT's stripe line), so its lines can
only undercount."""
import re, time

LINE = r'degraded acknowledgement, fragment|2 of 3 durable; marked degraded for rebuild on return \(rc=0\)'


def client(log):
    return len(re.findall(LINE, log)) + sum(map(int, re.findall(r'(\d+) more degraded acknowledgements', log)))


def status(k, env, c, node=1):
    """(pending or None while a group leader has not reported, rebuilt, retired, failures)."""
    out = k.mgmt(env, 'status', c.ep(node))[1]
    m = re.search(r'^Degraded chunks: (\d+|unknown) .*rebuilt=(\d+) retired=(\d+) failures=(\d+)', out, re.M)
    assert m, out
    return (None if m[1] == 'unknown' else int(m[1])), int(m[2]), int(m[3]), int(m[4])


def total(k, env, c, node=1):
    """'N (pending P rebuilt B retired T)', once both leaders have reported."""
    end = time.time() + 30
    while (s := status(k, env, c, node))[0] is None:
        assert time.time() < end, ('degraded count stayed unknown', s)
        time.sleep(0.5)
    return f'{s[0] + s[1] + s[2]} (pending {s[0]} rebuilt {s[1]} retired {s[2]})'
