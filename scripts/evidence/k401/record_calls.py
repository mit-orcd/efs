"""K401: run in a tree's root. Makes same_chunk_writers.py print every call's duration ("CALLS writer=N s s ..."),
not only the longest. Applied alike to every arm of k122_three_arms.sh; never committed into the driver."""
p = 'scripts/evidence/task-gb/same_chunk_writers.py'
s = open(p).read()


def sub(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


sub("                    r['longest'] = max(r['longest'], time.monotonic() - t0)\n",
    "                    r['longest'] = max(r['longest'], time.monotonic() - t0)\n"
    "                    r.setdefault('calls', []).append(time.monotonic() - t0)\n")
sub("        oks = sum(r['ok'] for r in res)\n",
    "        for w, r in enumerate(res):\n"
    "            print('CALLS writer=%d %s' % (w, ' '.join('%.4f' % d for d in r.get('calls', []))), flush=True)\n"
    "        oks = sum(r['ok'] for r in res)\n")
open(p, 'w').write(s)
