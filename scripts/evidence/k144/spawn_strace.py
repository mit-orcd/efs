#!/usr/bin/env python3
"""spawn_strace.py: which system call creates each process that tests/k33_daemons.py starts. Run from the root of a built
tree (efs-fuse, efs-mgmt, tests/faults/efsd) on Linux, in a mount namespace this user is root in, with strace. Starts
three members, calls efs-mgmt once, mounts, lazy-unmounts (fuser, fusermount3 -uz), mounts again and closes
(fusermount3 -u), all under strace, and prints one line per program: how many starts, and the clone flags of each kind.
copies = starts without CLONE_VM (a copy-on-write fork). Exit 1 if there is any, or a program was not seen.
spawn_strace.py check TRACE: TRACE is `strace -f -e trace=clone,clone3,fork,vfork,execve -o TRACE` of any program;
prints how many processes that program's own threads created and how many of them copied it (no CLONE_VM). Exit 1 if
any did, or none was created."""
import collections, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

PROGRAMS = ('efsd', 'efs-fuse', 'efs-mgmt', 'fuser', 'fusermount3')
LINE = re.compile(r'^(\d+)\s+(.*)$')


def calls(lines):
    """(pid, whole call text) in trace order, unfinished calls joined to their resumption"""
    open_ = {}
    for line in lines:
        m = LINE.match(line.rstrip('\n'))
        if not m:
            continue
        pid, text = m.groups()
        if text.endswith('<unfinished ...>'):
            open_[pid] = text[:-len('<unfinished ...>')]
            continue
        r = re.match(r'<\.\.\. \w+ resumed>(.*)$', text)
        if r:
            text = open_.pop(pid, '') + r.group(1)
        yield pid, text


def starts(lines):
    """[(program, creating call, its flags)] of every successful execve of PROGRAMS"""
    made, execs = {}, []
    for pid, text in calls(lines):
        call = text.split('(', 1)[0]
        ret = re.search(r'\)\s+= (\d+)', text)
        if call in ('clone', 'clone3', 'fork', 'vfork') and ret:
            flags = re.search(r'flags=([A-Z0-9_|]+)', text)
            made[ret.group(1)] = (call, flags.group(1) if flags else '')
        elif call == 'execve' and ret and ret.group(1) == '0':
            path = re.match(r'execve\("([^"]*)"', text).group(1)
            if os.path.basename(path) in PROGRAMS:
                execs.append((pid, os.path.basename(path)))
    # a child may run its execve() before strace prints the parent's resumed call: look the parent up at the end
    return [(program,) + made.get(pid, ('?', '')) for pid, program in execs]


assert starts(['1 clone3({flags=CLONE_VM|CLONE_VFORK, exit_signal=SIGCHLD}, 88 <unfinished ...>',
               '2 execve("/x/efsd", ["efsd"], 0x1 /* 2 vars */) = 0',
               '1 <... clone3 resumed>)    = 2',
               '1 clone(child_stack=NULL, flags=CLONE_CHILD_SETTID|SIGCHLD, child_tidptr=0x1) = 3',
               '3 execve("/usr/bin/fuser", ["fuser"], 0x1 /* 2 vars */) = 0']) == [
    ('efsd', 'clone3', 'CLONE_VM|CLONE_VFORK'), ('fuser', 'clone', 'CLONE_CHILD_SETTID|SIGCHLD')]


def own_children(lines):
    """flags of every process (not thread) created by a thread of the traced program, which strace prints first"""
    root, made = None, []
    for pid, text in calls(lines):
        root = root or pid
        ret = re.search(r'\)\s+= (\d+)', text)
        call = text.split('(', 1)[0]
        if call in ('clone', 'clone3', 'fork', 'vfork') and ret:
            flags = re.search(r'flags=([A-Z0-9_|]+)', text)
            flags = 'CLONE_VM|CLONE_VFORK' if call == 'vfork' else flags.group(1) if flags else ''
            made.append((pid, ret.group(1), flags.split('|')))
    mine, grew = {root}, True
    while grew:
        grew = False
        for parent, child, flags in made:
            if parent in mine and 'CLONE_THREAD' in flags and child not in mine:
                mine.add(child)
                grew = True
    return ['|'.join(flags) for parent, _, flags in made if parent in mine and 'CLONE_THREAD' not in flags]


assert own_children(['1 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 2',
                     '2 clone(child_stack=NULL, flags=CLONE_CHILD_SETTID|SIGCHLD) = 3',
                     '3 clone(child_stack=NULL, flags=SIGCHLD) = 4',
                     '1 vfork() = 5', '1 fork() = 6']) == ['CLONE_CHILD_SETTID|SIGCHLD', 'CLONE_VM|CLONE_VFORK', '']


def inner(root):
    sys.path.insert(0, str(root / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k144s-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        c.wait_voters((1, 2, 3), lambda i, v: k.voters_ok(c.node_id(i), v, 3), timeout=90)
        k.mgmt(c.env, 'raft-status', c.ep(1))
        m = k.Mount(c, 1, 'm')
        m.lazy('spawn_strace.py')
        m.close()
        k.Mount(c, 1, 'm2').close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


def main():
    root = Path.cwd()
    if sys.argv[1:] == ['inner']:
        return inner(root)
    if sys.argv[1:2] == ['check']:
        made = own_children(open(sys.argv[2], errors='replace'))
        copied = [f for f in made if 'CLONE_VM' not in f.split('|')]
        print(dict(collections.Counter(made)))
        print('processes created by the program %d, copies of it %d' % (len(made), len(copied)))
        sys.exit(1 if copied or not made else 0)
    with tempfile.NamedTemporaryFile(prefix='efs-k144s-', suffix='.strace') as trace:
        subprocess.check_call(['strace', '-f', '-e', 'trace=clone,clone3,fork,vfork,execve', '-o', trace.name,
                               sys.executable, '-B', os.path.abspath(__file__), 'inner'])
        found = starts(open(trace.name, errors='replace'))
    by = collections.defaultdict(collections.Counter)
    for program, call, flags in found:
        by[program]['%s %s' % (call, flags)] += 1
    for program in PROGRAMS:
        print(program, dict(by[program]))
    copies = sum('CLONE_VM' not in flags.split('|') for _, _, flags in found)
    missing = [p for p in PROGRAMS if not by[p]]
    print('starts %d, copies %d, not seen %s, python %s' % (len(found), copies, missing, sys.version.split()[0]))
    sys.exit(1 if copies or missing else 0)


if __name__ == '__main__':
    main()
