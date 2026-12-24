#!/usr/bin/env python3
"""K395 offline. Exercise selector, writer, restart and cleanup snippets, never import the live driver."""
import ast
import errno
import itertools
import sys
from pathlib import Path
from types import SimpleNamespace

path = Path(__file__).with_name('test_k106_accept_starved.py')
src = path.read_text()
tree = ast.parse(src)
start, end = src.index('which = sys.argv'), src.index('BOUND =')
assert start < end < src.index('import k33_daemons') < src.index('tempfile.mkdtemp')
selector = compile(src[start:end], str(path), 'exec')


def select(args):
    ns = dict(sys=SimpleNamespace(argv=[str(path), *args], exit=sys.exit, exc_info=sys.exc_info))
    exec(selector, ns)
    return ns


# The driver rewrites sixcut to four six episodes. Verify dispatch too:
# a selected name with no matching branch used to finish without running.
loop, = [n for n in ast.walk(tree) if isinstance(n, ast.For)
         and ast.unparse(n.iter) == 'enumerate(which, 1)']
branch = next(n for n in loop.body if isinstance(n, ast.If) and ast.unparse(n.test) == "s == 'handover'")
predicates = []
while isinstance(branch, ast.If):
    predicates.append(compile(ast.Expression(branch.test), str(path), 'eval'))
    branch = branch.orelse[0] if branch.orelse else None

ordinary = ['handover', 'all_starved', 'two_starved', 'one_healthy', 'toggle', 'prlimit', 'calls']
special = ['six', 'sixcut', 'sixcalls']
names = ordinary + special
for args in [[], ['invalid'], *([n] for n in names), *itertools.product(names, repeat=2)]:
    invalid = 'invalid' in args or (len(args) > 1 and any(n in special for n in args))
    try:
        ns = select(args)
    except SystemExit as exc:
        assert invalid and exc.code, args
    else:
        assert not invalid, args
        cut = list(args) == ['sixcut']
        assert ns['CUT'] == cut
        assert ns['IDS'] == ((1, 2, 3, 4, 5, 6) if args and args[0] in special else (1, 2, 3))
        assert ns['which'] == (['six'] * 4 if cut else list(args) or ordinary[:-1])
        for name in ns['which']:
            assert sum(eval(test, {'s': name}) for test in predicates) == 1, name


def snippet(nodes):
    return compile(ast.Module(nodes, type_ignores=[]), str(path), 'exec')


helpers = snippet([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith('k395_')])
arm, = [n.body for n in ast.walk(tree) if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
        and isinstance(n.test.comparators[0], ast.Tuple)
        and 'six' in ast.literal_eval(n.test.comparators[0])]
restart = snippet([n for n in arm if isinstance(n, ast.If) and
                   ast.unparse(n.test) in ("s == 'six'", 'CUT')])
cleanup, = [snippet(n.finalbody) for n in arm if isinstance(n, ast.Try) and n.finalbody]


class BadPlacement:
    def __repr__(self):
        raise ValueError('bad placement')


def check(mode, value, fuse, prior, fault):
    ns = select([mode])
    events = []
    output = []

    class Sink:
        def write(self, line):
            events.append('write')
            if fault == 'broken':
                raise BrokenPipeError
            output.append(line[:-1] if fault == 'short' else line)
            return len(output[-1])

        def flush(self):
            events.append('flush')
            if fault == 'flush':
                raise OSError

    def step(name):
        events.append(name)
        if fault == name:
            raise RuntimeError(name)

    def finish(after):
        assert after == 21
        events.append('end')
        return 1, 0, .1

    wr = SimpleNamespace(ops=[(0, 20., 0, 'fsync'), (21, .1, 0, 'fsync'),
                              (1, .2, 16, 'open'), (2, .3, 0, 'write'), (3, .4, 0, 'close')],
                         lost=[('never returned', 'worker2')], end=finish) if fuse else None
    ns['sys'].stdout = None if fault == 'missing' else Sink()
    ns.update(s='six', episode=len(ns['which']), wr=wr, settled=21, shimmed=lambda i: {},
              os=SimpleNamespace(environ={} if value is None else {'K395_CONTROL': value}),
              c=SimpleNamespace(stop=lambda i: events.append(('stop', i)),
                                restart=lambda i, **kw: events.append(('restart', i)),
                                wait_members=lambda ids, n, **kw: events.append(('members', ids, n))),
              k=SimpleNamespace(place_leaders=lambda c, i, groups=(0, 2): dict.fromkeys(groups, i)),
              initial=BadPlacement() if fault == 'format' else {0: 3, 2: 3},
              print=lambda *a, **kw: events.append('legacy'),
              ids=(2, 3, 5, 6), count=lambda i, text: 0, time=SimpleNamespace(monotonic=lambda: 0.),
              clear_all=lambda: step('clear'), wait=lambda *a: step('wait'))
    exec(helpers, ns)
    exec(restart, ns)
    cut = mode == 'sixcut'
    assert events == ([('stop', 1), ('restart', 1), ('members', (1,), 6)] if cut else [])
    events.clear()
    if not prior:
        ns.update(lead={0: 1, 2: 4}, n_hand=2)
    original = RuntimeError('scenario')
    try:
        try:
            if prior:
                raise original
        finally:
            exec(cleanup, ns)
    except RuntimeError as exc:
        if fault in ('clear', 'wait'):
            assert str(exc) == fault
        else:
            assert prior and exc is original
    else:
        assert not prior and fault not in ('clear', 'wait')

    expected = (['end'] if fuse else []) + (['legacy'] if fuse and prior else []) + ['clear']
    if fault != 'clear':
        expected.append('wait')
    if fault not in ('clear', 'wait', 'missing', 'format'):
        expected.append('write')
        if fault not in ('short', 'broken'):
            expected.append('flush')
    assert events == expected, (fault, events)
    if fault not in ('ok', 'flush'):
        assert not output or (fault == 'short' and not output[0].endswith(' END\n'))
        return
    line, = output
    control = cut and bool(value)
    label = 'sixcut-control' if control else mode
    assert line.startswith(f"K395 mode={label} argv={[mode]!r} K395_CONTROL={value!r} ")
    assert line.count('\n') == 1 and line.endswith(' END\n')
    episodes = 4 if cut else 1
    assert f'present={value is not None} truthy={bool(value)} episode={episodes}/{episodes}' in line
    assert f'initial={{0: 3, 2: 3}} member1_restart_wait_returned={cut}' in line
    assert 'control_placement=' + ('{0: 1}' if control else 'None') in line
    assert 'post_restart=' + ('{0: 3, 2: 3}' if cut else 'None') in line
    assert ('while_starved=None hand_overs=None' if prior else 'while_starved={0: 1, 2: 4} hand_overs=2') in line
    if fuse:
        for field in ("'fsync': (2, 20.0)", "'open': (1, 0.2)", "'write': (1, 0.3)",
                      "'close': (1, 0.4)", "unfinished_threads=['worker2']"):
            assert field in line
    else:
        assert 'no FUSE: calls not run' in line


arms = [('six', None), ('six', '0'), ('sixcut', None), ('sixcut', ''), ('sixcut', '0')]
faults = ['ok', 'missing', 'broken', 'short', 'flush', 'format', 'clear', 'wait']
for arm, fuse, prior, fault in itertools.product(arms, (False, True), (False, True), faults):
    check(*arm, fuse, prior, fault)
print('K395 offline: 112 selector checks, 160 restart/cleanup/output cases PASS')


# Run one iteration without constructing a mount, starting a thread or opening a file.
writer_class = snippet([n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Writers'])


def one_write(result, jump=0, after=101, alive=False):
    clock = SimpleNamespace(now=100., offset=0.)
    events = []
    stop = SimpleNamespace(stopped=False)
    stop.set = lambda: setattr(stop, 'stopped', True)
    stop.is_set = lambda: stop.stopped

    def opened(*args):
        assert not events, 'unexpected retry'
        events.append('open')
        clock.now += 1
        return 7

    def write(fd, data):
        assert fd == 7 and len(data) == 65536
        events.append('write')
        clock.now += 20
        clock.offset += jump
        if isinstance(result, OSError):
            raise result
        return result

    def close(fd):
        assert fd == 7
        events.append('close')
        stop.set()

    fake_os = SimpleNamespace(O_CREAT=1, O_WRONLY=2, O_EXCL=4, open=opened, write=write,
                              fsync=lambda fd: events.append('fsync'), close=close)
    ns = dict(os=fake_os, PAYLOAD=b'x' * 65536, time=SimpleNamespace(monotonic=lambda: clock.now,
                                                                     time=lambda: clock.now + clock.offset))
    exec(writer_class, ns)
    exec(helpers, ns)
    wr = object.__new__(ns['Writers'])
    wr.m = SimpleNamespace(path=Path('inert'))
    wr.stop, wr.ops, wr.synced, wr.failed, wr.bad = stop, [], [], [], []
    wr.th = [SimpleNamespace(name='worker', join=lambda timeout: events.append(('join', timeout)),
                             is_alive=lambda: alive)]
    wr.run(0)
    summary = wr.end(after)
    return wr, events, summary, ns['k395_calls'](wr)


# The same 20 s write either starts at settlement or crosses it. A wall
# correction during that call must not move the following fsync across it.
for jump in (-60, 0, 60):
    for after in (101, 110):
        for result in (65536, 65535, 0, OSError(errno.EIO, 'injected')):
            wr, events, summary, receipt = one_write(result, jump, after)
            full = result == 65536
            error = errno.EIO if isinstance(result, OSError) else (
                0 if full else f'short write {result}/65536')
            assert events == ['open', 'write'] + (['fsync'] if full else []) + ['close', ('join', 120)]
            assert wr.stop.is_set() and wr.ops[1] == (101., 20., error, 'write')
            assert wr.done(after=after) == int(full)
            assert (len(wr.synced), len(wr.failed), len(wr.bad)) == ((1, 0, 0) if full else (0, 1, 1))
            assert "'write': (1, 20.0)" in receipt
            entry = (1., 'write', 20., error)
            assert wr.lost == ([] if full else [entry])
            if after == 101:
                assert not wr.early and wr.errs == wr.lost
                assert summary == (3 if full else 1, int(not full), 20.)
            else:
                assert wr.early == [entry] and not wr.errs
                assert summary == (2 if full else 0, 0, 0.)
            if full:
                assert wr.ops[2:] == [(121., 0., 0, 'fsync'), (121., 0., 0, 'close')]

wr, _, _, receipt = one_write(65536, alive=True)
assert wr.lost == [('never returned', 'worker')] and "unfinished_threads=['worker']" in receipt
# Include driver boundaries outside Writers.run. time_ns is only a mount name.
# The wall clock is read in two places only, to compare with the stamps of log lines; no duration comes from it.
wall = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Assign) and 'time.time()' in ast.unparse(n)]
assert sorted(wall) == ['flagged_wall = time.time()', 'offset = time.time() - time.monotonic()'], wall
assert sum(isinstance(n, ast.Call) and ast.unparse(n.func) == 'time.time' for n in ast.walk(tree)) == 2
print('K395 offline: 24 write/clock/boundary cases and unfinished worker PASS')
