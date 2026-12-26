#!/usr/bin/env python3
"""usage: make_cells.py TREE BYTES: copies of the K106 cell with the Raft log cut every BYTES of commands.
Writes TREE/tests/cell_cut.py and cell_cut_killed.py (member 3 SIGKILLed instead of stopped). The test drops every
EFS_FAULT_ variable of its environment, so the copy sets EFS_FAULT_SNAP_BYTES itself. Needs an EFS_FAULTS=1 build."""
import sys
from pathlib import Path


def once(src, old, new):
    assert src.count(old) == 1, old
    return src.replace(old, new)


t, n = Path(sys.argv[1]) / 'tests', int(sys.argv[2])
line = "    env['EFS_TRANSPORT'] = os.environ.get('K106_TRANSPORT', 'tcp')"
cut = once((t / 'test_k106_halt_fsync_live.py').read_text(), line, f"    env['EFS_FAULT_SNAP_BYTES'] = '{n}'\n{line}")
(t / 'cell_cut.py').write_text(cut)
cut = once(cut, 'c.procs[STOP].send_signal(signal.SIGSTOP)', "c.stop(STOP, signal.SIGKILL); print('  member killed', flush=True)")
(t / 'cell_cut_killed.py').write_text(once(cut, 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join', 'pass\n        th.join'))

# WRONG as run at 7693136610: only the boot elections log "became leader", so the victim is the boot leader of group 2,
# not the leader at the kill. K106 itself places groups 0 and 2 on member STOP (3): only runs with victim 3 count.
# The "leaders at the stop" column of slow.py has the same defect.
# cell_cut_leader2.py: the member that leads group 2 at the kill (by the members' logs) is SIGKILLed, not member 3
HELP = '''def leaders(c):
    """{group: (term, member, epoch of the line)} by the members' "became leader" lines."""
    out = {}
    for i in (1, 2, 3):
        for line in (c.dir / f'n{i}.log').read_text(errors='replace').splitlines():
            x = re.search(r'raft: group=(\\d+) became leader term=(\\d+)', line)
            if x and int(x[2]) >= out.get(int(x[1]), (0,))[0]:
                at = datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc)
                out[int(x[1])] = (int(x[2]), i, at.timestamp())
    return out


def kill_leader(c, group=2):
    before = leaders(c)
    term, victim, _ = before[group]
    led = sorted(g for g, v in before.items() if v[1] == victim)
    at = time.time()
    c.stop(victim, signal.SIGKILL)
    after = leaders(c)[group]
    moved = after[0] > term and after[2] < at
    print(f'  KILL t={at:.3f} member={victim} led={led} leaders={ {g: v[1] for g, v in sorted(before.items())} } mount_node={MOUNT_NODE}'
          + (' NOTRUN: the leader changed before the kill' if moved else ''), flush=True)


def main():'''
lead = once((t / 'cell_cut.py').read_text(), 'def main():', HELP)
lead = once(lead, 'import json', 'import datetime\nimport json') if 'import json\n' in lead else 'import datetime\n' + lead
lead = once(lead, 'c.procs[STOP].send_signal(signal.SIGSTOP)', 'kill_leader(c)')
(t / 'cell_cut_leader2.py').write_text(once(lead, 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join', 'pass\n        th.join'))
