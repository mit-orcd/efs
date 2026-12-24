import sys
p = sys.argv[1]
s = open(p).read()
def sub(a, b):
    global s
    assert s.count(a) == 1, (a, s.count(a))
    s = s.replace(a, b)
# old cluster: f, d, ln, then u
sub("    (a.path / 'ln').symlink_to('f')\n", "    (a.path / 'ln').symlink_to('f')\n    put(a.path / 'u', b'old-u')\n    put(a.path / 'w', b'old-w')\n")
# the fsync() process opens its file while the cluster is healthy
sub("    for node in (1, 2, 3):  # one by one", """    import subprocess, sys
    helper = subprocess.Popen([sys.executable, '-c', 'import os,sys,time\\nfd=os.open(sys.argv[1], os.O_WRONLY)\\nprint("ready", flush=True)\\nsys.stdin.readline()\\nt=time.time()\\ntry:\\n    os.pwrite(fd, b"Z"*8192, 0); os.fsync(fd); e=0\\nexcept OSError as x:\\n    e=x.errno\\nprint("%.3f %.3f %d" % (t, time.time(), e), flush=True)', str(a.path / 'w')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert helper.stdout.readline().strip() == 'ready'
    for node in (1, 2, 3):  # one by one""")
# waiting calls, begun while every member is down
sub("    cluster._first.clear()", """    import subprocess, sys
    waited = {}
    def waiting(name, fn):
        def run():
            t = time.time()
            try:
                got, e = fn(), 0
            except OSError as x:
                got, e = None, x.errno
            waited[name] = (t, time.time(), e, got)
        th = threading.Thread(target=run, daemon=True); th.name = name; th.start(); return th
    neighbour = subprocess.Popen([sys.executable, '-c', 'import os,sys,time\\nt=time.time()\\ntry:\\n    r=os.stat(sys.argv[1]).st_size; e=0\\nexcept OSError as x:\\n    r=None; e=x.errno\\nprint("waited stat: began %.3f ended %.3f errno %d value %s" % (t, time.time(), e, r), flush=True)', f'/proc/{os.getpid()}/fd/{reading}'])
    lookup_th = waiting('lookup', lambda: os.stat(a.path / 'd' / 'look').st_size)
    time.sleep(0.3)
    unlink_th = waiting('unlink', lambda: os.unlink(a.path / 'u'))
    helper.stdin.write('go\\n'); helper.stdin.flush()
    print('re-format begins %.3f' % time.time(), flush=True)
    cluster._first.clear()""")
# new cluster: the same numbers and names, other bytes
sub("    new = put(b.path / 'other-file', NEW)\n", """    new = put(b.path / 'other-file', NEW)
    (b.path / 'd').mkdir()
    (b.path / 'ln').symlink_to('other-file')
    put(b.path / 'u', b'new-u-bytes')
    put(b.path / 'w', b'new-w-bytes')
    put(b.path / 'd' / 'look', b'new-look')
""")
sub("    after = time.monotonic()\n", "    import select\n    print('at the fence %.3f still waiting: %s neighbour=%s' % (time.time(), [t.name for t in (lookup_th, unlink_th) if t.is_alive()] + ([\'fsync\'] if not select.select([helper.stdout], [], [], 0)[0] else []), neighbour.poll() is None), flush=True)\n    after = time.monotonic()\n")
sub("    a.close()  # fusermount3 -u of the fenced mount", """    for t in (lookup_th, unlink_th):
        t.join(90)
    t0, t1, e = helper.stdout.readline().split()
    waited['fsync'] = (float(t0), float(t1), int(e), None)\n    helper.wait(90)
    neighbour.wait(90)
    for n, (t0, t1, e, got) in sorted(waited.items()):
        print('waited %s: began %.3f ended %.3f errno %d value %s' % (n, t0, t1, e, got), flush=True)
    time.sleep(3)
    seen = {'w': (b.path / 'w').read_bytes() == b'new-w-bytes', 'other-file': (b.path / 'other-file').read_bytes() == NEW, 'u': (b.path / 'u').read_bytes() == b'new-u-bytes',
            'look': (b.path / 'd' / 'look').read_bytes() == b'new-look', 'names': sorted(os.listdir(b.path))}
    print('new cluster after: %s' % seen, flush=True)
    bad = [n for n, v in waited.items() if v[2] == 0]
    print('CELL %s' % ('PASS' if len(waited) == 3 and not bad and seen['other-file'] and seen['u'] and seen['look'] and seen['w'] else 'FAIL %s' % bad), flush=True)
    a.close()  # fusermount3 -u of the fenced mount""")
open(p, 'w').write(s)

# when each wrong read ran, against the stops and the re-format
s = open(p).read()
sub("    for node in (1, 2, 3):  # one by one: stop_all() would unmount A\n        cluster.stop(node)",
    "    for node in (1, 2, 3):  # one by one: stop_all() would unmount A\n        print('MARK stop %d begins %.3f' % (node, time.monotonic()), flush=True)\n        cluster.stop(node)\n        print('MARK stop %d done %.3f' % (node, time.monotonic()), flush=True)")
sub("    cluster._first.clear()", "    print('MARK re-format %.3f' % time.monotonic(), flush=True)\n    cluster._first.clear()")
sub("    leaked = sorted(", "    for i_, (s_, label, err, got) in enumerate(calls):\n        if not err and got not in (None, OLD, len(OLD)):\n            print('MARK WRONG %s began %.3f got %r, next call began %.3f, after=%.3f' % (label, s_, got, calls[i_ + 1][0] if i_ + 1 < len(calls) else 0, after), flush=True)\n    leaked = sorted(")
open(p, 'w').write(s)
