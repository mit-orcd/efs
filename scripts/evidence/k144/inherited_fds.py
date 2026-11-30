#!/usr/bin/env python3
"""inherited_fds.py: which descriptors a test process holds, which of them a process it starts the way
tests/k33_daemons.py starts a daemon (posix_spawn, close_fds=False, output to a log) keeps after the test ends, and
how long the runner then takes. Three runners: the python block of scripts/make_test_summary.sh, `make -j4` with a
plain recipe line, and `make -j4` with a recursive one ('+'); the last also with close_fds=True. Linux, from the
root of a tree, Python 3.9 or later, GNU make; no efs binary is needed. The stand-in daemon is `sleep 15`."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path

SLEEP = '/usr/bin/sleep'


def fds(pid):
    """['N=target', ...] of a process, '(inheritable)' where close-on-exec is not set"""
    out = []
    for f in sorted(map(int, os.listdir('/proc/%s/fd' % pid))):
        try:
            target = os.readlink('/proc/%s/fd/%d' % (pid, f))
            with open('/proc/%s/fdinfo/%d' % (pid, f)) as info:
                flags = int(info.read().split('flags:')[1].split()[0], 8)
        except OSError:
            continue  # the descriptor that lists the directory
        out.append('%d=%s%s' % (f, target, '' if flags & 0o2000000 else ' (inheritable)'))
    return out


def probe(name, close):
    test = fds('self')
    with open(name + '.log', 'w') as log:
        child = subprocess.Popen([SLEEP, '15'], stdout=log, stderr=subprocess.STDOUT, close_fds=close)
    with open(name + '.json', 'w') as out:
        json.dump(dict(test=test, daemon=fds(child.pid), pid=child.pid), out)


def main():
    if sys.argv[1:2] == ['probe']:
        return probe(sys.argv[2], sys.argv[3] == 'closed')
    me = '%s %s probe' % (sys.executable, os.path.abspath(__file__))
    script = Path('scripts/make_test_summary.sh').read_text()
    block = script.split('<<"EOP"\n')[1].split('\nEOP\n')[0]
    print(subprocess.check_output(['make', '--version'], text=True).splitlines()[0], '| python', sys.version.split()[0])
    with tempfile.TemporaryDirectory(prefix='efs-k144fd-') as work:
        w = Path(work)
        (w / 'cmds.txt').write_text(me + ' summary open\n')
        (w / 'Makefile').write_text('plain:\n\t%s plain open\nplus:\n\t+%s plus open\nplus-closed:\n\t+%s plus-closed closed\n'
                                    % (me, me, me))
        runs = [('summary', [sys.executable, '-'], block)]
        runs += [(t, ['sh', '-c', 'make -s -j4 %s 2>&1 | cat' % t], None) for t in ('plain', 'plus', 'plus-closed')]
        for name, argv, stdin in runs:
            began = time.monotonic()
            subprocess.run(argv, input=stdin, text=True, cwd=work, check=True, timeout=60)
            wall = time.monotonic() - began
            got = json.loads((w / (name + '.json')).read_text())
            try:
                os.kill(got.pop('pid'), 9)
            except ProcessLookupError:
                pass
            print(json.dumps(dict(runner=name, wall_s=round(wall, 2), **got)), flush=True)


if __name__ == '__main__':
    main()
