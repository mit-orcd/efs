"""tomb.py RUNS LOAD: the tombstone case of test_kv_lsm beside LOAD busy loops; failures and times."""
import subprocess, time, statistics as st, sys
n, load = int(sys.argv[1]), int(sys.argv[2])
L = [subprocess.Popen([sys.executable, '-c', 'while True: pass']) for _ in range(load)]
try:
    v, bad = [], 0
    for _ in range(n):
        t = time.monotonic(); r = subprocess.run(['./tests/test_kv_lsm', 'test_tombstone_work_pages'], capture_output=True); v.append(time.monotonic() - t); bad += r.returncode != 0
    print('%d runs beside %d busy loops: failed %d, median %.3f s, max %.3f s' % (n, load, bad, st.median(v), max(v)))
finally:
    for p in L: p.kill(); p.wait()
