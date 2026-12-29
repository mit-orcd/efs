import re, pathlib
D = pathlib.Path('/data1/12/k102g-71f6ff7dbf91')
rows = [l for l in (D/'out.w5').read_text().splitlines() if ' rc=' in l]
NAME = {'r101': '1.0.1', 'b9dd': '9dd05fa6d4', 'h1029': '1029e4006e'}
order_ok = 0; over = [0]*5; arm15 = {}
for i, l in enumerate(rows, 1):
    d, k = l.split()[:2]
    t = (D/'log'/('z-%s-%s.log' % (d, k))).read_text(errors='replace')
    store = pathlib.Path(re.search(r'^kept store (\S+)', t, re.M)[1])
    start = (store/'ma.log').read_text(errors='replace')[11:19]
    m = re.search(r'^WMAX ([\d.]+) writer=(\d) iteration=(\d+)', t, re.M)
    e = re.search(r'EIO=(\d+) other_errors=(\d+)', t); mn = re.search(r'min_acked=(\d+)', t)[1]
    cc = 'PASS' if 'content check: PASS' in t else 'FAIL'; rc = 'PASS' if 'identical: PASS' in t else 'FAIL'
    a, b, c, x = t.find('\nWMAX '), t.find('content check:'), t.find('replicas identical:'), t.find('\nTraceback')
    order_ok += 0 <= a < b < c < x and t.count('Traceback') == 1 and "'float' object is not iterable" in t
    w = float(m[1]); over[(i-1)//15] += w > 1.0
    print('| %d | %s | %s | %.3f | %s (%s) | %s | %s/%s, %s | %s | %s |' % (i, start, NAME[d], w, m[2], 'ma' if int(m[2]) % 2 == 0 else 'mb', m[3], e[1], e[2], mn, cc, rc))
print('ORDER %d of %d; BLOCKS %s' % (order_ok, len(rows), over))
for p, lab in (('x', 'shared'), ('y', 'pairs')):
    f = D/('out.w2' if p == 'x' else 'out.w4')
    print('EARLIER', lab); print(f.read_text())
print((D/'out.w').read_text())
