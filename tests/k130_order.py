"""K130 cells: the order of events of one round, read from the logs (client log, members' logs) and the test's own clock.

A green round proves the path only if the leader change landed inside the window: the pull seen, then the change, then the
replay's apply. Both sides stamp UTC milliseconds ('2026-12-22T14:17:04.037Z'), the test uses time.time() on the same host.
"""
import datetime, re


def epoch(line):
    m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+)Z', line)
    return datetime.datetime.strptime(m.group(1), '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp() if m else None


def holds(text, ino):
    """{'held_reply','rel_reply','held_put','rel_put'}: the first line of each U1 hold of this inode in the mount's log text."""
    got = {}
    for line in text.splitlines():
        m = re.search(rf'u1-(held|released) phase=(reply|put) ino={ino} ', line)
        if m and (m.group(1) + '_' + m.group(2)) not in got:
            got[m.group(1) + '_' + m.group(2)] = epoch(line)
    return got


def receipts(c, ino, after):
    """[(epoch, member file, attempts)] of 'report-receipt ... outcome=applied' lines for the inode after the time `after`."""
    out = []
    for i in c.ports:
        f = c.dir / f'n{i}.log'
        for line in (f.read_text(errors='replace').splitlines() if f.exists() else []):
            m = re.search(rf'report-receipt .* ino={ino} .*outcome=applied attempts=(\d+)', line)
            t = epoch(line) if m else None
            if m and t >= after:
                out.append((t, f.name, int(m.group(1))))
    return sorted(out)
