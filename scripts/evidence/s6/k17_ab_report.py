#!/usr/bin/env python3
"""k17_ab_report.py WORK LOG PHASE SRC N W125 | --table FILE...: read one c1_one_host.py run of the K017 two-source comparison
(k17_ab.sh), or classify its saved reads; W125 is the w125_concurrent.py of the run (its content model).

Prints one `RUN` line, one `READ` line per saved mismatching read of either client (out/mismatch-a, -b: sources local,
remote, final, final-reread) and one `FILE` line per such file's settled content (out/settled, read from a fresh mount
after both clients ended). A read is cut into efs's 128 KiB chunks and each is labelled against version k (the highest
whose modification had begun when the read ended; the expected version for client A's own reads) and k-1, compared by
prefix: `k`, `k-1`, `both` (the same in both), `zeros` or `OTHER`; `mib` rolls these up per 1 MiB write(2) block of the
harness (`mixed`: more than one of k, k-1, zeros). An `OTHER` chunk is printed again in 4 KiB pieces. Each file's
modifications and client A's mount-log lines naming the inode go to WORK/report/NAME.

Class `truncate-in-flight` (coordinator, Nov 27, provisional: an in-flight state for this harness; whether the product
may show it is an open contract question): the read is version k's bytes then zeros up to k-1's length, k is a `shrink`
whose window overlaps the read's, and the re-read or the settled content is version k. The chunk that holds both is
then labelled `k+zeros`. The window compared is what A's writes log holds, open start to close end (the ftruncate's
own start is not logged), against the read's start to the time its bytes were saved. A zeros chunk where k-1 had data
is `OTHER` unless k truncates (shrink or rewrite) and is in flight. Each READ line has one `class=`:
`truncate-in-flight`, `OTHER`, `rewrite-in-flight`, or `rest` (none of these). --table counts them per phase and source
from the RUN, READ and FILE lines of the files given, and prints every `rest`, truncate and OTHER read.

Exit 0 nothing wrong and no saved read; 1 keep the stores; 2 the harness did not run to its verdicts (end the series);
3 wrong data, end the series and tell: an OTHER chunk, settled content that is not the writer's last version (a file
that is gone is not), a BAD-STAYS re-read, or a mismatch client A read on its own files. --self-check runs it over a
generated run directory and a made-up content model.
"""
import importlib.util, json, re, sys, tempfile, traceback
from collections import Counter
from pathlib import Path

CHUNK, FINE = 128 << 10, 4 << 10   # EFS_DEFAULT_CHUNK_SIZE; the harness's write(2) block is the model's WRITE_CHUNK
FINAL = re.compile(r'^final live=.*$', re.M)


def fields(line):
    return {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', line)}


def load(path):
    spec = importlib.util.spec_from_file_location('w125_model', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def label(piece, off, vk, vp):
    if not piece:
        return 'empty'
    is_k, is_p = vk[off:off + len(piece)] == piece, vp is not None and vp[off:off + len(piece)] == piece
    if is_k or is_p:
        return 'both' if is_k and is_p else 'k' if is_k else 'k-1'
    return 'zeros' if piece == bytes(len(piece)) else 'OTHER'


def classify(got, vk, vp, block, cut=True):
    """(chunk labels counted, 1 MiB labels counted, [(offset, 4 KiB labels counted) of each OTHER chunk])"""
    chunks = [(o, label(got[o:o + CHUNK], o, vk, vp)) for o in range(0, len(got), CHUNK)]
    if not cut and vp is not None:   # zeros over k-1's data with no truncate of k in flight
        chunks = [(o, 'OTHER' if l == 'zeros' and vp[o:o + CHUNK][:len(got) - o].strip(b'\0') else l) for o, l in chunks]
    blocks, other = Counter(), []
    for b in range(0, len(got), block):
        seen = {l for o, l in chunks if b <= o < b + block}
        rest = seen - {'both'}
        blocks['OTHER' if 'OTHER' in seen else 'both' if not rest else rest.pop() if len(rest) == 1 else 'mixed'] += 1
    for o, l in chunks:
        if l == 'OTHER':
            end = min(o + CHUNK, len(got))
            other.append((o, Counter(label(got[p:min(p + FINE, end)], p, vk, vp) for p in range(o, end, FINE))))
    return Counter(l for _, l in chunks), blocks, other


def counts(c):
    return ','.join(f'{k}:{c[k]}' for k in sorted(c)) or 'none'


def report(work, log, phase, src, n, model):
    work, text = Path(work), Path(log).read_text(errors='replace')
    out, who = work / 'out', f'{phase} {src} {n}'
    sides = {}
    for s in 'ab':
        f = out / f'{s}.txt'
        sides[s] = f.read_text(errors='replace') if f.exists() else ''
    verdict = re.search(r'^VERDICT K17 (PASS|FAIL).*$', text, re.M)
    finals = {s: FINAL.search(t) for s, t in sides.items()}
    if not verdict or not all(finals.values()):
        print(f'RUN {who} HARNESS-FAILED verdict={bool(verdict)} final_a={bool(finals["a"])} final_b={bool(finals["b"])}')
        return 2
    a, b = fields(finals['a'].group()), fields(finals['b'].group())
    cls = {c: len(re.findall(rf'^{c} ', sides['b'], re.M)) for c in ('TRANSIENT', 'BAD-HEALED', 'BAD-STAYS')}
    capped = sum(len(re.findall(r'^SAVE-CAP ', t, re.M)) for t in sides.values())
    mods = {}
    if (out / 'a.stopped').exists():
        for line in (out / 'a.stopped').read_text().splitlines():
            name, v, op, ok, t0, t1 = line.split('\t')
            mods.setdefault(name, []).append((int(v), op, ok == '1', float(t0), float(t1)))
    lines, names, inos, total, wrong, kinds = [], {}, {}, Counter(), [], Counter()
    for meta in sorted(out.glob('mismatch-*/*/meta.json'), key=lambda p: (p.parts[-3], int(p.parent.name))):
        d, side = json.loads(meta.read_text()), meta.parts[-3][-1]
        name, source = d['name'], d['source']
        names[name] = True
        if side == 'a' and 'ino' in d:
            inos[name] = d['ino']
        inos.setdefault(name, d.get('ino'))
        rows = mods.get(name, [])
        k = d.get('version') if source == 'local' else None
        if k is None:
            k = max((v for v, _, _, t0, _ in rows if t0 <= d['save_time']), default=0)
        got = (meta.parent / name).read_bytes()
        vk, vp = model.contents(name, k), model.contents(name, k - 1) if k else None
        overlap = [r for r in rows if r[3] <= d['save_time'] and r[4] >= d['read_time']]
        flight = [f'v{v}:{op}:ok={int(ok)}' for v, op, ok, _, _ in overlap]
        mine = next((r for r in overlap if r[0] == k), None)
        op = mine[1] if mine else None
        end = out / 'settled' / name
        failed = [w for w, holds in (
            ('shape', vp is not None and len(vk) < len(vp) and got == vk + bytes(len(vp) - len(vk))),
            ('k-is-a-shrink-in-flight', op == 'shrink'),
            ('re-read-or-settled-is-k', d.get('settled') is True and d.get('version') == k
             or end.is_file() and end.read_bytes() == vk)) if not holds]
        chunks, blocks, other = classify(got, vk, vp, model.WRITE_CHUNK, op in ('shrink', 'rewrite'))
        if not failed:
            for c in (chunks, blocks):
                if 'OTHER' in c:
                    c['k+zeros'] = c.pop('OTHER')
            other = []
        kind = 'truncate-in-flight' if not failed else 'OTHER' if other else 'rewrite-in-flight' if op == 'rewrite' else 'rest'
        kinds[kind] += 1
        total.update(chunks)
        if not failed:
            lines.append(f'TRUNC {who} {side} {source} {name} len={len(got)} len_k={len(vk)} len_k-1={len(vp)} '
                         f'A_v{k}_shrink_open_to_close={mine[3]:.6f}..{mine[4]:.6f} '
                         f'read_start_to_saved={d["read_time"]:.6f}..{d["save_time"]:.6f}')
        lines.append(f'READ {who} {side} {source} {name} class={kind} len={len(got)} k={k} len_k={len(vk)} '
                     f'len_k-1={len(vp) if vp is not None else "-"} chunks={counts(chunks)} mib={counts(blocks)} '
                     f'in_flight={",".join(flight) or "none"}')
        for off, fine in other:
            older = [j for j in range(model.MAX_VERSIONS + 1)
                     if model.contents(name, j)[off:off + CHUNK] == got[off:off + CHUNK]]
            lines.append(f'OTHER {who} {name} {source} offset={off} equals_version={",".join(map(str, older)) or "none"} '
                         f'4k={counts(fine)} not_truncate_class={",".join(failed)}')
            wrong.append('other')
    mount = work / 'k17' / 'a.log'
    log_a = mount.read_text(errors='replace').splitlines() if mount.exists() else []
    unread = False
    for name in names:
        rows = mods.get(name, [])
        last = max((v for v, _, ok, _, _ in rows if ok), default=0)
        f = out / 'settled' / name
        if f.is_file():
            got = f.read_bytes()
            same = [j for j in range(model.MAX_VERSIONS + 1) if model.contents(name, j) == got]
            state = 'last' if got == model.contents(name, last) else f'version-{same[0]}' if same else 'no-version'
            state += f' len={len(got)} chunks={counts(classify(got, model.contents(name, last), None, model.WRITE_CHUNK)[0])}'
        elif Path(f'{f}.gone').exists():
            state = 'gone'
        elif Path(f'{f}.error').exists():
            state = 'error ' + Path(f'{f}.error').read_text()
        else:
            state, unread = 'not-read', True
        if not state.startswith(('last ', 'gone', 'not-read')):
            wrong.append('settled')
        named = [l for l in log_a if inos.get(name) and re.search(rf'\bino={inos[name]}\b', l)]
        dest = work / 'report' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(''.join(f'modification v{v} {op} ok={int(ok)} {t0:.6f}..{t1:.6f}\n' for v, op, ok, t0, t1 in rows)
                        + ''.join(l + '\n' for l in named))
        lines.append(f'FILE {who} {name} last_version={last} settled={state} modifications={len(rows)} '
                     f'mount_a_lines={len(named)}')
    print(f'RUN {who} K17={verdict.group(1)} a_bad={a["verified_bad"]} a_mismatch={a["mismatch"]} a_errors={a["errors"]} '
          f'b_bad={b["verified_bad"]} b_mismatch={b["mismatch"]} b_settled={b.get("settled", 0)} '
          f'b_unsettled={b.get("unsettled", 0)} b_errors={b["errors"]} ' + ' '.join(f'{k}={v}' for k, v in cls.items())
          + f' saved_reads={sum(kinds.values())} classes={counts(kinds)} not_saved={capped} chunks={counts(total)}')
    for line in lines:
        print(line)
    if wrong or cls['BAD-STAYS'] or a['verified_bad'] or a['mismatch']:
        return 3
    if unread:
        return 2
    keep = names or b['verified_bad'] or b['mismatch'] or a['errors'] or b['errors'] or verdict.group(1) != 'PASS'
    return 1 if keep else 0


def table(text):
    """The label table: per phase and source, from RUN, READ and FILE lines."""
    seen, show = {}, []
    for line in text.splitlines():
        m = re.match(r'(RUN|READ|FILE) (\S+ \S+) (\d+) ', line)
        if not m:
            continue
        t = seen.setdefault(m[2], Counter())
        if m[1] == 'RUN':
            t['runs'] += 1
        elif m[1] == 'FILE':
            t['file ' + re.search(r' settled=(\S+)', line)[1]] += 1
        else:
            kind = re.search(r' class=(\S+)', line)[1]
            t[kind] += 1
            if kind == 'rewrite-in-flight':
                t['empty'] += ' len=0 ' in line
                for label_, n in re.findall(r'(k-1|k|both|zeros):(\d+)', re.search(r' chunks=(\S+)', line)[1]):
                    t['chunk ' + label_] += int(n)
            else:
                show.append(line)
    out = []
    for key, t in sorted(seen.items()):
        out += [f'{key}: runs={t["runs"]}',
                f'  rewrite-in-flight reads={t["rewrite-in-flight"]} (empty={t["empty"]}) chunks new={t["chunk k"]} '
                f'old={t["chunk k-1"]} both={t["chunk both"]} zeros={t["chunk zeros"]}',
                f'  truncate-in-flight reads={t["truncate-in-flight"]}',
                f'  OTHER reads={t["OTHER"]}',
                f'  rest reads={t["rest"]}',
                '  files ' + ' '.join(f'{k[5:]}={t[k]}' for k in sorted(t) if k.startswith('file '))]
    return '\n'.join(out + show)


def self_check():
    import contextlib, io, types
    big = 3 * CHUNK
    versions = {0: b'A' * big, 1: b'B' * big, 2: b'C' * (big + 10)}
    model = types.SimpleNamespace(contents=lambda name, v: versions.get(v, b''), MAX_VERSIONS=2, WRITE_CHUNK=1 << 20)
    assert classify(b'C' * CHUNK + b'B' * CHUNK + bytes(7), versions[2], versions[1], 1 << 20)[:2] == \
        (Counter({'k': 1, 'k-1': 1, 'zeros': 1}), Counter({'mixed': 1}))
    assert classify(b'', versions[2], versions[1], 1 << 20) == (Counter(), Counter(), [])
    assert classify(b'B' * 5, versions[2], b'B' * 9, 1 << 20)[0] == Counter({'k-1': 1})
    assert classify(b'B' * 5, b'B' * 9, b'B' * 7, 1 << 20)[:2] == (Counter({'both': 1}), Counter({'both': 1}))
    c = classify(b'C' * FINE + b'z' * (CHUNK - FINE), versions[2], versions[1], 1 << 20)
    assert c[0] == Counter({'OTHER': 1}) and c[2] == [(0, Counter({'OTHER': 31, 'k': 1}))], c
    t = Path(tempfile.mkdtemp())
    w, log = t / 'w', t / 'log'
    out = w / 'out'
    (w / 'k17').mkdir(parents=True)
    out.mkdir()
    line = 'final live=2 verified_bad={} missing=0 mismatch={} errors=0 deleted=0 settled=0 unsettled=0\n'
    log.write_text('VERDICT K17 PASS x\n')
    (out / 'a.stopped').write_text('w0/f\t1\trewrite\t1\t10.0\t12.0\nw0/f\t2\tappend\t1\t20.0\t21.0\n')

    def run(a_bad=0, b_bad=0, said=''):
        (out / 'a.txt').write_text(line.format(a_bad, 0))
        (out / 'b.txt').write_text(said + line.format(b_bad, 0))
        with contextlib.redirect_stdout(io.StringIO()) as got:
            return report(w, log, 'p', 's', 1, model), got.getvalue()
    assert run()[0] == 0
    assert run(b_bad=1)[0] == 1
    assert run(a_bad=1)[0] == 3
    assert run(said='BAD-STAYS w0/f: x\n')[0] == 3
    assert run(said='BAD-HEALED w0/f: x\n', b_bad=1)[0] == 1

    def saved(i, got, source='remote', side='b', end=21.0, **more):
        d = out / f'mismatch-{side}' / str(i)
        (d / 'w0').mkdir(parents=True, exist_ok=True)
        (d / 'w0/f').write_bytes(got)
        (d / 'meta.json').write_text(json.dumps(dict(name='w0/f', source=source, ino=5, read_time=end - 0.5, save_time=end, **more)))
    (w / 'k17/a.log').write_text('x ino=5 y\nx ino=55 y\n')
    saved(1, b'C' * CHUNK + b'B' * 7 + bytes(CHUNK - 7))   # second chunk: neither
    (out / 'settled/w0').mkdir(parents=True)
    (out / 'settled/w0/f').write_bytes(versions[2])
    rc, said = run()
    assert rc == 3 and 'k=2 len_k=393226 len_k-1=393216 chunks=OTHER:1,k:1 mib=OTHER:1 in_flight=v2:append:ok=1' in said \
        and 'offset=131072 equals_version=none 4k=OTHER:1,zeros:31' in said, said
    saved(1, b'B' * 100, end=11.0)                          # k=1: v2 had not begun
    rc, said = run()
    assert rc == 1 and 'k=1 ' in said and 'chunks=k:1 ' in said and 'in_flight=v1:rewrite:ok=1' in said, said
    assert 'FILE p s 1 w0/f last_version=2 settled=last len=393226 chunks=k:4 modifications=2 mount_a_lines=1' in said, said
    for content, state in ((versions[1], 'settled=version-1 '), (b'x', 'settled=no-version ')):
        (out / 'settled/w0/f').write_bytes(content)
        rc, said = run()
        assert rc == 3 and state in said, said
    (out / 'settled/w0/f').unlink()
    assert run()[0] == 2                                    # a saved file nobody read again
    (out / 'settled/w0/f.gone').touch()
    assert run()[0] == 1
    (out / 'settled/w0/f.gone').unlink()
    (out / 'settled/w0/f.error').write_text('EIO')
    assert run()[0] == 3
    assert 'not_saved=1' in run(said='SAVE-CAP remote: w0/f not saved\n')[1]
    log.write_text('VERDICT harness FAIL\n')
    assert run()[0] == 2
    # truncate in flight: v2 shrinks v1 to a prefix; the read has v1's length, v2's bytes and zeros
    log.write_text('VERDICT K17 PASS x\n')
    (out / 'settled/w0/f.error').unlink()
    versions.update({1: bytes(range(1, 251)) * 1600, 2: (bytes(range(1, 251)) * 1600)[:1000]})
    cut = versions[2] + bytes(len(versions[1]) - 1000)
    settled = out / 'settled/w0/f'

    def case(got=cut, op='shrink', end=21.0, reread=2, final=versions[0]):
        (out / 'a.stopped').write_text(f'w0/f\t1\trewrite\t1\t10.0\t12.0\nw0/f\t2\t{op}\t1\t20.0\t21.0\n')
        settled.write_bytes(final)
        saved(1, got, end=end, settled=reread is not None, version=reread)
        return run()
    rc, said = case(final=versions[2])
    assert rc == 1 and 'class=truncate-in-flight ' in said and '\nOTHER ' not in said \
        and 'chunks=k+zeros:1,zeros:3 ' in said and 'classes=truncate-in-flight:1 ' in said \
        and 'TRUNC p s 1 b remote w0/f len=400000 len_k=1000 len_k-1=400000 A_v2_shrink_open_to_close=20.000000..21.000000 ' \
            'read_start_to_saved=20.500000..21.000000' in said, said
    assert 'truncate-in-flight reads=1' in table(said) and 'p s: runs=1' in table(said), table(said)
    for want, kw in (('shape', dict(got=cut[:-1])), ('shape', dict(got=cut[:-1] + b'x')),
                     ('k-is-a-shrink-in-flight', dict(op='overwrite')),
                     ('k-is-a-shrink-in-flight', dict(end=30.0)),
                     ('re-read-or-settled-is-k', dict(reread=1)), ('re-read-or-settled-is-k', dict(reread=None))):
        rc, said = case(**kw)
        assert 'class=OTHER ' in said and re.search(rf'not_truncate_class=\S*{want}', said) and rc == 3, (want, kw, said)
    assert 'class=truncate-in-flight ' in case(reread=3, final=versions[2])[1]   # settled content alone is enough
    # zeros over k-1's data: allowed only while a truncate of k is in flight
    gap = versions[1][:CHUNK] + bytes(len(versions[1]) - CHUNK)
    for kw, kind in ((dict(), 'rest'), (dict(op='rewrite'), 'rewrite-in-flight'), (dict(end=30.0), 'OTHER'),
                     (dict(op='append'), 'OTHER')):
        rc, said = case(got=gap, final=versions[2], **kw)
        assert f'class={kind} ' in said and rc == (3 if kind == 'OTHER' else 1), (kw, said)
    said = case(got=b'', op='rewrite', final=versions[2])[1]
    assert 'rewrite-in-flight reads=1 (empty=1)' in table(said), table(said)
    said = case(got=gap, op='rewrite', final=versions[2])[1]
    assert 'chunks new=0 old=1 both=0 zeros=3' in table(said) and 'files last=1' in table(said), table(said)
    print('k17_ab_report self-check PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        self_check()
    elif sys.argv[1:2] == ['--table']:
        print(table(''.join(Path(f).read_text() for f in sys.argv[2:])))
    else:
        try:
            sys.exit(report(*sys.argv[1:6], load(sys.argv[6])))
        except Exception:   # Python's own exit 1 would read as "keep the run and go on"
            traceback.print_exc()
            sys.exit(2)
