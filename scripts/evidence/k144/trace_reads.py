#!/usr/bin/env python3
"""trace_reads.py [-v] TRACE...: what a mount traced by strace-fuse.sh did for each FUSE READ. Each TRACE is a
MOUNT.strace with its MOUNT.log beside it (member ports). A READ is the 40-byte FUSE header (opcode 15) plus offset and
size read from /dev/fuse; its reply is the writev() with the same unique id, made by the same thread. Between the two,
that thread's socket calls are listed per connection: member (by connect() port), bytes sent, and every receive count.
Prints totals; -v adds one line per READ. The file read is named by the reply's first bytes against the E3 test's
payloads, as far as strace kept them (64 bytes). Without arguments: a self-check."""
import collections, hashlib, re, struct, sys

LINE = re.compile(r'^(\d+)\s+(\d\d:\d\d:\d\d\.\d+) (.*)$')


def unescape(s):
    """the bytes of a strace -x string body"""
    out, i = bytearray(), 0
    simple = {'n': 10, 't': 9, 'r': 13, 'v': 11, 'f': 12, '"': 34, '\\': 92}
    while i < len(s):
        if s[i] != '\\':
            out.append(ord(s[i])); i += 1
        elif s[i + 1] == 'x':
            out.append(int(s[i + 2:i + 4], 16)); i += 4
        else:
            out.append(simple[s[i + 1]]); i += 2
    return bytes(out)


STR = re.compile(r'"((?:[^"\\]|\\.)*)"')


def calls(lines):
    """(tid, time, text) of every finished call; an unfinished one is joined with its resumption and keeps its end"""
    open_ = {}
    for line in lines:
        m = LINE.match(line.rstrip('\n'))
        if not m:
            continue
        tid, t, text = m.groups()
        if text.endswith('<unfinished ...>'):
            open_[tid] = text[:-len('<unfinished ...>')]
            continue
        r = re.match(r'<\.\.\. \w+ resumed>(.*)$', text)
        if r:
            text = open_.pop(tid, '') + r.group(1)
        yield tid, t, text


def ret(text):
    m = re.search(r'\)\s+= (-?\d+)(?: [A-Z]+ \([^)]*\))?(?: <[\d.]+>)?$', text)
    return int(m.group(1)) if m else None


def reads(lines):
    """one dict per FUSE READ: tid, t, node, off, size, reply (error, length, first bytes), conns {fd: [port, sent, [recv]]}"""
    port, live, fuse_fd, out = {}, {}, set(), []
    for tid, t, text in calls(lines):
        name = text.split('(', 1)[0]
        r = ret(text)
        a = re.match(r'\w+\((\d+)', text)
        fd = int(a.group(1)) if a else None
        if name == 'connect':
            m = re.search(r'sin_port=htons\((\d+)\)', text)
            if m:
                port[fd] = int(m.group(1))
        elif name == 'close':
            port.pop(fd, None)
        elif name == 'read' and r and r >= 60 and fd not in port:
            m = STR.search(text)
            b = unescape(m.group(1)) if m else b''
            if len(b) >= 60 and struct.unpack_from('<II', b) == (r, 15):
                unique, node = struct.unpack_from('<QQ', b, 8)
                off, size = struct.unpack_from('<QI', b, 48)
                fuse_fd.add(fd)
                live[tid] = dict(tid=tid, t=t, unique=unique, node=node, off=off, size=size, conns={})
        elif name == 'writev' and fd in fuse_fd and tid in live:
            parts = [unescape(s) for s in STR.findall(text)]
            if parts and len(parts[0]) == 16 and struct.unpack_from('<Q', parts[0], 8)[0] == live[tid]['unique']:
                q = live.pop(tid)
                q.update(error=struct.unpack_from('<i', parts[0], 4)[0], got=(r or 16) - 16,
                         head=parts[1] if len(parts) > 1 else b'', end=t)
                out.append(q)
        elif tid in live and fd in port and r is not None and r >= 0:
            c = live[tid]['conns'].setdefault(fd, [port[fd], 0, []])
            if name in ('writev', 'write', 'sendto', 'sendmsg'):
                c[1] += r
            elif name in ('recvfrom', 'recvmsg', 'read', 'readv'):
                c[2].append(r)
    return out


def names_by_head():
    sz = lambda n: 4096 + (sum(n.encode()) * 7919) % (300 * 1024)
    return {hashlib.shake_256(n.encode()).digest(16): (n, sz(n))
            for n in ('r%d/w%d-%05d' % (r, w, i) for r in range(1, 6) for w in range(3) for i in range(3000))}


def report(paths, verbose):
    names = names_by_head()
    total = collections.Counter()
    shapes = collections.Counter()
    for path in paths:
        nodes = {}
        try:
            for line in open(path[:-len('.strace')] + '.log'):
                m = re.search(r'node id=(\d+) [\d.]+:(\d+)', line)
                if m:
                    nodes[int(m.group(2))] = int(m.group(1))
        except OSError:
            pass
        seen = set()
        for q in reads(open(path, errors='replace')):
            who = names.get(q['head'][:16], (None, None))
            again = q['node'] in seen
            seen.add(q['node'])
            small = who[1] is not None and who[1] < 65536
            conns = sorted(('n%s' % nodes.get(p, '?:%d' % p), sent, got) for p, sent, got in q['conns'].values())
            received = sum(sum(c[2]) for c in conns)
            kind = ('re-read' if again else 'first read') + (', file < 64 KiB' if small else ', larger or unnamed')
            total[kind] += 1
            total[kind + ': no receive'] += received == 0
            total['receive of 2896'] += any(2896 in c[2] for c in conns)
            if small:
                shapes[(kind, tuple((c[1], tuple(c[2])) for c in conns))] += 1
            if verbose:
                print(path.rsplit('/', 1)[-1], q['t'], who[0], 'off', q['off'], 'size', q['size'], 'got', q['got'],
                      'err', q['error'], 'again' if again else 'first', conns)
    print('TOTAL', dict(total))
    for (kind, shape), n in shapes.most_common(8):
        print('SHAPE %5d  %s: per connection (bytes sent, receive counts) %s' % (n, kind, shape))


def check():
    hdr = lambda b: ''.join('\\x%02x' % x for x in b)
    q = struct.pack('<IIQQIIII', 80, 15, 7, 42, 0, 0, 0, 0) + struct.pack('<QQI', 1, 4096, 8192)
    t = ['10  00:00:00.1 connect(3, {sa_family=AF_INET, sin_port=htons(5000), sin_addr=inet_addr("127.0.0.1")}, 16) = 0 <0.1>',
         '10  00:00:00.2 read(5, "%s"..., 135168) = 80 <0.1>' % hdr(q[:64]),
         '10  00:00:00.3 writev(3, [{iov_base="\\x00", iov_len=1}], 1) = 21 <0.1>',
         '10  00:00:00.4 recvfrom(3,  <unfinished ...>',
         '11  00:00:00.5 recvfrom(3, "x", 4, 0, NULL, NULL) = 1 <0.1>',
         '10  00:00:00.6 <... recvfrom resumed>"abcd", 4, 0, NULL, NULL) = 4 <0.1>',
         '10  00:00:00.7 writev(5, [{iov_base="%s", iov_len=16}, {iov_base="hi\\n", iov_len=3}], 2) = 19 <0.1>'
         % hdr(struct.pack('<IiQ', 19, 0, 7))]
    [r] = reads(t)
    assert (r['node'], r['off'], r['size'], r['got'], r['head'], r['conns']) == (42, 4096, 8192, 3, b'hi\n', {3: [5000, 21, [4]]})
    print('trace_reads.py self-check OK')


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '-v']
    if args:
        report(args, '-v' in sys.argv)
    else:
        check()
