#!/usr/bin/env python3
"""Share of the client's samples on the line that bumps g_rdcache.tick, wherever the compiler put it (also inlined).
usage: tickshare.py PERF_DATA PID EFS_FUSE [TICK]   TICK: the counter's symbol+offset as objdump prints it"""
import collections, re, subprocess, sys
data, pid, binary = sys.argv[1:4]
tick = sys.argv[4] if len(sys.argv) > 4 else None
out = lambda *a: subprocess.run(a, capture_output=True, text=True, check=True).stdout
func, sites, pend = None, {}, None
asm = out('objdump', '-d', '--no-show-raw-insn', binary)
if not tick:    # the source says which counter: the only global g_rdcache word taking a locked add
    words = collections.Counter(re.findall(r'lock (?:x?add|inc)\S* [^#\n]*# \S+ <(g_rdcache\+0x[0-9a-f]+)>', asm))
    tick = words.most_common(1)[0][0]
    print('locked adds on g_rdcache words:', dict(words))
for line in asm.splitlines():
    m = re.match(r'[0-9a-f]+ <(\S+)>:$', line)
    if m:
        func, start = m[1], int(line.split()[0], 16)
        continue
    m = re.match(r' *([0-9a-f]+):\t(.*)', line)
    if not m:
        continue
    at = int(m[1], 16) - start
    if pend:
        sites[(pend, at)] = 'next'
        pend = None
    if re.match(r'lock ', m[2]) and f'<{tick}>' in m[2]:
        sites[(func, at)] = 'add'
        pend = func
print('counter', tick, 'sites', len(sites) // 2, 'in', sorted({f for f, _ in sites}))
hits, total = collections.Counter(), 0
for line in out('perf', 'script', '-i', data, '--pid', pid, '-F', 'ip,sym,symoff,dso').splitlines():
    total += 1
    m = re.match(r' *[0-9a-f]+ (\S+?)\+0x([0-9a-f]+) \(.*efs-fuse\)', line)
    if m and (m[1], int(m[2], 16)) in sites:
        hits[m[1], sites[m[1], int(m[2], 16)]] += 1
assert total, 'no samples of this pid'
print('hits', dict(hits))
print(f'COUNTER LINE SHARE {100 * sum(hits.values()) / total:.2f} % ({sum(hits.values())} of {total} samples of the client)')
