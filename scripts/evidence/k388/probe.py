#!/usr/bin/env python3
# K388 probe: run from the root of a scratch tree; edits scripts/evidence/k190/append_beside.py.
# Then: K388_ARM=nob|onemount (scope), K388_ALIGN=N (A's buffer starts N bytes into a page), K388_MIB=N (pwrite size), K388_IOV=N, K388_SWAP=1 (A and B change mounts).
p = 'scripts/evidence/k190/append_beside.py'
t = open(p).read()
def rep(a, b):
    global t
    assert t.count(a) == 1, a
    t = t.replace(a, b)
rep("                            call('A', 'fsync', lambda: os.fsync(fd))\n",
    "                            call('A', 'fsync', lambda: os.fsync(fd))\n"
    "                            after = os.fstat(fd).st_size\n"
    "                            print(f'SIZE {name} k={k} before={before} at={at} len={len(data)} end={at + len(data)} '\n"
    "                                  f'after={after} short={max(0, at + len(data) - after)}', flush=True)\n")
rep("                            at = os.fstat(fd).st_size\n",
    "                            at = before = os.fstat(fd).st_size\n")
rep("                    finally:\n                        call('A', 'close', lambda: os.close(fd))\n",
    "                        print(f'END {name} fstat={os.fstat(fd).st_size} mine={max(a + len(d) for a, d in blocks.items())}', flush=True)\n"
    "                    finally:\n                        call('A', 'close', lambda: os.close(fd))\n")
rep("                try:\n                    fd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)\n",
    "                arm = os.environ.get('K388_ARM', '')\n"
    "                if arm == 'nob':\n"
    "                    turn.set()\n"
    "                    return\n"
    "                try:\n"
    "                    fd = os.open((A if arm == 'onemount' else B).path / name, os.O_WRONLY | os.O_APPEND)\n")
rep("                n['compared'] += 1\n",
    "                n['compared'] += 1\n"
    "                print(f'FINAL {name} size_C={len(got)} A_last_end={max(a + len(d) for a, d in blocks.items())}', flush=True)\n")
rep("call('A', 'pwrite', lambda: os.pwrite(fd, data, at))",
    "call('A', 'pwrite', lambda: put(fd, aligned(data), at))")
rep("        A, B, C = mounts\n",
    "        A, B, C = (mounts[1], mounts[0], mounts[2]) if os.environ.get('K388_SWAP') else mounts\n")
rep("def main():\n",
    "def aligned(data):\n"
    "    import mmap\n"
    "    k = int(os.environ.get('K388_ALIGN', 0))\n"
    "    m = mmap.mmap(-1, len(data) + 8192)\n"
    "    m[k:k + len(data)] = data\n"
    "    return memoryview(m)[k:k + len(data)]\n\n\n"
    "def put(fd, buf, at):  # K388_IOV=N: pwritev() of N-byte segments\n"
    "    n = int(os.environ.get('K388_IOV', 0))\n"
    "    return os.pwritev(fd, [buf[i:i + n] for i in range(0, len(buf), n)], at) if n else os.pwrite(fd, buf, at)\n\n\n"
    "def main():\n")
rep("digest(MIB)", "digest(int(os.environ.get('K388_MIB', 1)) * MIB)")
open(p, 'w').write(t)
