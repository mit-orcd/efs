#!/usr/bin/env python3
# Adds a block map to append_beside.py: what every byte of a bad file is, served to C, to a fresh mount and after a member restart.
p = 'scripts/evidence/k190/append_beside.py'
t = open(p).read()
a = "            if shape in ('below', 'past') and not bad:\n"
assert t.count(a) == 1
t = t.replace(a, "            if shape in ('below', 'past', 'idle', 'closed') and not bad:\n")
a = "                n['compared'] += 1\n"
assert t.count(a) == 1
block = a + """                def filemap(got):
                    lab = bytearray(len(got))  # 0 zero, 1 b, 2 other, 3.. A block k at its own offset
                    for i, x in enumerate(got):
                        lab[i] = 0 if x == 0 else 1 if x == 98 else 2
                    order = sorted(blocks)
                    for k, at in enumerate(order):
                        for i, x in enumerate(got[at:at + len(blocks[at])]):
                            if x == blocks[at][i]:
                                lab[at + i] = 3 + k
                    seg = [[m.start(), m.end(), m.group(0)[0]] for m in re.finditer(rb'(?s)(.)\\1*', bytes(lab))]
                    out = []
                    for s, e, v in seg:  # chance matches and chance zero/b bytes of under 16 bytes join the run before
                        if out and (e - s < 16 or out[-1][2] == v):
                            out[-1][1] = e
                        else:
                            out.append([s, e, v])
                    name_of = lambda v: 'zero' if v == 0 else 'b' if v == 1 else 'other' if v == 2 else f'A{v - 3}'
                    return [f'  [{s},{e}) len {e - s} {name_of(v)}' for s, e, v in out]
                def where(got):
                    out = []
                    for k, at in enumerate(sorted(blocks)):
                        d = blocks[at]
                        out.append(f'  A{k} written at [{at},{at + len(d)}): head found at {got.find(d[:64])}, tail ends at '
                                   f'{got.find(d[-64:]) + 64 if d[-64:] in got else -1}, in place {got[at:at + len(d)] == d}')
                    return out
                inos = os.stat(C.path / name).st_ino
                turns = sum(c.log(i).count(f'k211 turn ino={inos} ') for i in (1, 2, 3))
                print(f'FILE {name} ino={inos} size={len(got)} turns={turns} bad={bool(bad)}', flush=True)
                if bad:
                    print('MAP served to C', *where(got), *filemap(got), sep='\\n', flush=True)
                    for m in (A, B, C):
                        m.closing = True
                        m.close()
                    D = Mount(c, 2, 'd-2', env=env)
                    mounts = [D]
                    d = (D.path / name).read_bytes()
                    print(f'fresh mount after A, B and C unmounted: size {len(d)}, same as C {d == got}', flush=True)
                    D.closing = True
                    D.close()
                    for i in (1, 2, 3):
                        c.stop(i)
                    for i in (1, 2, 3):
                        c.restart(i, quota='8G')
                    time.sleep(10)
                    E = Mount(c, 1, 'e-1', env=env)
                    mounts = [E]
                    e = (E.path / name).read_bytes()
                    print(f'fresh mount after all three members restarted: size {len(e)}, same as C {e == got}', flush=True)
                    A = B = C = E
"""
open(p, 'w').write(t.replace(a, block))

