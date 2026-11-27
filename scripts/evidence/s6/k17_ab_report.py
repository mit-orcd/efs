#!/usr/bin/env python3
"""k17_ab_report.py WORK LOG PHASE SRC N: read one c1_one_host.py run of the K017 two-source comparison (k17_ab.sh).

Prints one `RUN` line and one `FILE` line per file B's final check read wrong (from the bytes kept in out/mismatch-b),
with the version lengths the read has, A's modifications in flight during that read and A's mount-log lines naming the
inode (all of them in WORK/report/NAME). Exit 0 nothing wrong, 1 something to keep the stores for, 2 the harness did
not run to its verdicts (end the series), 3 a mismatch that survived: a BAD-STAYS re-read, or a mismatch client A saw
on its own files (end the series and tell). --self-check runs it over a generated run directory.
"""
import json, re, sys, tempfile
from pathlib import Path

FINAL = re.compile(r'^final live=.*$', re.M)


def fields(line):
    return {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', line)}


def report(work, log, phase, src, n):
    work, text = Path(work), Path(log).read_text(errors='replace')
    out = work / 'out'
    sides = {}
    for s in 'ab':
        f = out / f'{s}.txt'
        sides[s] = f.read_text(errors='replace') if f.exists() else ''
    verdict = re.search(r'^VERDICT K17 (PASS|FAIL).*$', text, re.M)
    finals = {s: FINAL.search(t) for s, t in sides.items()}
    if not verdict or not all(finals.values()):
        print(f'RUN {phase} {src} {n} HARNESS-FAILED verdict={bool(verdict)} final_a={bool(finals["a"])} final_b={bool(finals["b"])}')
        return 2
    a, b = fields(finals['a'].group()), fields(finals['b'].group())
    cls = {c: len(re.findall(rf'^{c} ', sides['b'], re.M)) for c in ('TRANSIENT', 'BAD-HEALED', 'BAD-GONE', 'BAD-STAYS')}
    print(f'RUN {phase} {src} {n} K17={verdict.group(1)} a_bad={a["verified_bad"]} a_mismatch={a["mismatch"]} a_errors={a["errors"]} '
          f'b_bad={b["verified_bad"]} b_mismatch={b["mismatch"]} b_errors={b["errors"]} '
          + ' '.join(f'{k}={v}' for k, v in cls.items()))
    mods = {}
    if (out / 'a.stopped').exists():
        for line in (out / 'a.stopped').read_text().splitlines():
            name, v, op, ok, t0, t1 = line.split('\t')
            mods.setdefault(name, []).append((int(v), op, ok, float(t0), float(t1)))
    reads = {}
    for m in sorted(out.glob('mismatch-b/*/meta.json'), key=lambda p: int(p.parent.name)):
        d = json.loads(m.read_text())
        if d['source'] in ('final', 'final-reread'):
            reads.setdefault(d['name'], {})[d['source']] = d
    mount = work / 'k17' / 'a.log'
    log_a = mount.read_text(errors='replace').splitlines() if mount.exists() else []
    for name, r in reads.items():
        d, again = r.get('final'), r.get('final-reread')
        if not d:
            continue
        same_len = [c['version'] for c in d.get('candidates', []) if c['len'] == d['actual_len']]
        rows = mods.get(name, [])
        flight = [f'v{v}:{op}:ok={ok}' for v, op, ok, t0, t1 in rows if t0 <= d['save_time'] and t1 >= d['read_time']]
        named = [l for l in log_a if 'ino' in d and re.search(rf'\bino={d["ino"]}\b', l)]
        dest = work / 'report' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(''.join(f'modification v{v} {op} ok={ok} {t0:.6f}..{t1:.6f}\n' for v, op, ok, t0, t1 in rows)
                        + f'first read {d["read_time"]:.6f}..{d["save_time"]:.6f}\n' + ''.join(l + '\n' for l in named))
        said = re.search(rf'^((?:TRANSIENT|BAD-[A-Z]+)) {re.escape(name)}: ', sides['b'], re.M)
        print(f'FILE {phase} {src} {n} {name} class={said.group(1) if said else "-"} first_len={d["actual_len"]} '
              f'len_of_version={",".join(map(str, same_len)) or "none"} reread_len={again["actual_len"] if again else "-"} '
              f'in_flight={",".join(flight) or "none"} modifications={len(rows)} mount_a_lines={len(named)}')
    if cls['BAD-STAYS'] or a['verified_bad'] or a['mismatch']:
        return 3
    wrong = b['verified_bad'] or b['mismatch'] or a['errors'] or b['errors'] or verdict.group(1) != 'PASS' or cls['TRANSIENT']
    return 1 if wrong else 0


def self_check():
    t = Path(tempfile.mkdtemp())
    out, mm = t / 'w/out', t / 'w/out/mismatch-b'
    (t / 'w/k17').mkdir(parents=True)
    out.mkdir()
    line = 'final live=2 verified_bad={} missing=0 mismatch={} errors=0 deleted=0\n'
    log = t / 'log'
    log.write_text('VERDICT K17 PASS x\n')

    def run(a_bad=0, b_bad=0, said=''):
        (out / 'a.txt').write_text(line.format(a_bad, 0))
        (out / 'b.txt').write_text(said + line.format(b_bad, 0))
        return report(t / 'w', log, 'p', 's', 1)
    assert run() == 0
    assert run(b_bad=1) == 1
    assert run(a_bad=1) == 3
    assert run(b_bad=1, said='BAD-HEALED w0/f1: x\n') == 1
    assert run(said='TRANSIENT w0/f1: x\n') == 1
    (out / 'a.stopped').write_text('w0/f1\t4\trewrite\t1\t10.0\t12.0\nw0/f1\t5\tappend\t1\t20.0\t21.0\n')
    for i, (source, length) in enumerate((('final', 0), ('final-reread', 7)), 1):
        (mm / str(i)).mkdir(parents=True)
        (mm / str(i) / 'meta.json').write_text(json.dumps(dict(name='w0/f1', source=source, actual_len=length, ino=5,
            read_time=11.0, save_time=11.5, candidates=[dict(version=0, len=9), dict(version=3, len=0)])))
    (t / 'w/k17/a.log').write_text('x ino=5 y\nx ino=55 y\n')
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()) as got:
        assert run(b_bad=1, said='BAD-STAYS w0/f1: x\n') == 3
    assert ('FILE p s 1 w0/f1 class=BAD-STAYS first_len=0 len_of_version=3 reread_len=7 in_flight=v4:rewrite:ok=1 '
            'modifications=2 mount_a_lines=1') in got.getvalue(), got.getvalue()
    log.write_text('VERDICT harness FAIL\n')
    assert run() == 2
    print('k17_ab_report self-check PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        self_check()
    else:
        sys.exit(report(*sys.argv[1:6]))
