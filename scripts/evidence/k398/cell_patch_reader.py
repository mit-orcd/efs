import sys
p = sys.argv[1]
s = open(p).read()
def sub(a, b):
    global s
    assert s.count(a) == 1, (a, s.count(a))
    s = s.replace(a, b)
# the reader is its own process, which never forks (P2, K010): the cell's helpers start beside no read
sub("""    reader = threading.Thread(target=loop, args=(reading, a.path / 'f'), daemon=True)
    reader.start()
""", """    import pickle
    records, stopfile = cluster.dir / 'reads', cluster.dir / 'stop'
    reader = os.fork()
    if not reader:
        try:
            def watch():
                while not stopfile.exists():
                    time.sleep(0.05)
                stop.set()
            threading.Thread(target=watch, daemon=True).start()
            calls.clear()
            loop(reading, a.path / 'f')
            records.write_bytes(pickle.dumps(calls))
        finally:
            os._exit(0)
""")
sub("""    stop.set()
    reader.join(60)
    assert not reader.is_alive(), 'the reader is stuck'
""", """    stopfile.touch()
    os.waitpid(reader, 0)
    calls.extend(pickle.loads(records.read_bytes()))
    calls.sort(key=lambda c: c[0])
    print('MARK reader process: %d calls' % len(calls), flush=True)
""")
open(p, 'w').write(s)
