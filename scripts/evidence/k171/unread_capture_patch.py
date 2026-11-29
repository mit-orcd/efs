#!/usr/bin/env python3
"""unread_capture_patch.py [PUT_DELAY_MS]: run at the root of a THROWAWAY copy of the tree, never of a checkout to
commit. report_rounds.py then answers the slow files' PUTs PUT_DELAY_MS late (default 300) and, for a slow file with a
whole 1 MiB write uploaded and unread by the other mount at its quiet, prints two `k171w` lines on stderr: the file at
the quiet, and 5 s later (how many of those chunks are still unread, which chunks are not uploaded). With K171_CAPTURE
set to an existing directory it also keeps the mount's trace (<file>-<pid>.log at the quiet, -later.log 5 s later) and
the member logs there. Read the traces with put_windows.py.
"""
import sys
from pathlib import Path

delay = int(sys.argv[1]) if sys.argv[1:] else 300
p = Path('scripts/evidence/k171/report_rounds.py')
s = p.read_text()
assert s.count('40, 0.05, 300)') == 2
s = s.replace('40, 0.05, 300)', f'40, 0.05, {delay})')
a = "        if slow and missing:\n"
assert s.count(a) == 1
s = s.replace(a, """        if slow and any(set(range(i // 8 * 8, i // 8 * 8 + 8)) <= landed for i in unread):
            keep = os.environ.get('K171_CAPTURE')
            print(f'k171w {name} ino={ino}: a whole write uploaded and unread: missing={missing} unread={len(unread)} size={max(sizes, default=0)} reports={len(sizes)} quiet={still >= 4}', file=sys.stderr)
            if keep:
                (Path(keep) / f'{name}-{os.getpid()}.log').write_text(A.text()[mark:])
                for src in work.rglob('*.log'):
                    shutil.copy(src, Path(keep) / f'{name}-{os.getpid()}-{"_".join(src.relative_to(work).parts)}')
            time.sleep(5)
            with open(B.path / name, 'rb', buffering=0) as other:
                later = [i for i in unread if os.pread(other.fileno(), chunk, i * chunk) != block[i * chunk % len(block):][:chunk]]
            now = A.text()[mark:]
            up = {int(i) for i in re.findall(rf'dcache ino={ino} ci=(\\d+) put-(?:record|SKIP-old)', now)}
            left = sorted(set(range((writes << 20) // chunk)) - up)
            first = min((i // 8 for i in left), default=writes)
            print(f'k171w {name}: 5 s later unread={len(later)} reports={len(irec.findall(now))} not-uploaded={left[:6]} first-incomplete-write={first} unread-below-it={sum(i // 8 < first for i in later)} size={max((int(v) for v in irec.findall(now)), default=0)}', file=sys.stderr)
            if keep:
                (Path(keep) / f'{name}-{os.getpid()}-later.log').write_text(now)
""" + a)
p.write_text(s)
print(f'patched: slow files {delay} ms late, capture of whole writes uploaded and unread')
