"""Synthetic, local K256 bundles exercising the command-line validator."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(root, case):
    members = ['fcstor003', 'fcstor004', 'fcstor005']
    client = 'fcstor006'
    cfg = dict(build='c4', commit='a'*40, members=members, client=client,
               binaries={k: sha(k.encode()) for k in ('efsd', 'efs-fuse', 'efs-mgmt')},
               load=dict(threads=2, mounts=1, seconds=8))
    bookings = {h: dict(id=h, role='client' if h == client else 'member', exclusive=True,
                        campaign='demo') for h in members + [client]}
    samples, lines = {}, []
    plan = dict(**cfg, bookings=bookings, campaign='demo', samples=samples)
    if case == 'booking':
        bookings[client]['id'] = members[0]
    if case == 'overlap':
        plan['client'] = members[0]
    for r, first in enumerate([1, 2, 3, 2, 3, 1]):
        for arm in ('together', 'split'):
            tag = f'demo-{arm}{r}'
            folder = root / tag
            folder.mkdir()
            placement = [first, first if arm == 'together' else first % 3 + 1]
            total = 8000 if arm == 'together' else {'over': 9601, 'inverted': 16000}.get(case, 9600)
            if case == 'medians':
                total = ([800, 800, 8000, 8000, 80000, 80000] if arm == 'together'
                         else [1600, 1600, 16000, 800, 160000, 8000])[r]
            row = dict(**cfg, arm=arm, run=r, net='rdma', logs=tag, device='mlx5_0',
                       asked=placement, leaders=placement[:], mount_members=[1+r%3],
                       apply_waits=dict(bins={}), elapsed_ns=8000000000, files_per_s=round(total/8), took=8,
                       workers=[dict(id=0, ok=True, files=1), dict(id=1, ok=True, files=total-1)])
            logs = []
            last = tag == 'demo-split5'
            for i, host in enumerate(members, 1):
                data = (f'{tag} {host}\nefsd: transport rdma: rdma on mlx5_0 (TCP carries setup)\n').encode()
                path = folder / f'n{i}.log'
                if last and i == 3:
                    if case == 'fabric':
                        data = data.replace(b'mlx5_0', b'mlx5_2')
                    if case == 'reuse':
                        data = (root / 'demo-split0/n3.log').read_bytes()
                stamp = b'2026-12-17T05:15:22.703Z '
                if case == 'all-stamped' or (last and i == 3 and case.startswith('stamp-')):
                    original = data
                    data = data.replace(b'efsd: transport', stamp + b'efsd: transport')
                    if case == 'stamp-duplicate':
                        data += original
                    for name, old, new in [('device', b'mlx5_0', b'mlx5_2'),
                                           ('auto', b'transport rdma', b'transport auto'),
                                           ('precision', b'.703Z', b'.70Z'),
                                           ('date', b'12-17T', b'02-31T'),
                                           ('zone', b'Z ', b'+00:00 '),
                                           ('space', b'Z ', b'Z  '),
                                           ('suffix', b'setup)', b'setup) extra')]:
                        if case == 'stamp-' + name:
                            data = data.replace(old, new)
                path.write_bytes(data)
                if last and i == 3 and case == 'stamp-stale':
                    data = original  # bind the old bytes to the newly stamped file
                logs.append(dict(run_id=tag, host=host, member=i, complete=True, fresh=True, sha256=sha(data)))
            if last:
                if case == 'absent':
                    path.unlink()
                if case == 'hash':
                    path.write_bytes(b'changed')
                if case == 'stale':
                    logs[2]['run_id'] = 'demo-split0'
                if case == 'partial':
                    logs[1]['complete'] = False
                if case == 'worker':
                    row['workers'][0]['ok'] = False
                if case == 'lost':
                    row['workers'].pop()
                if case == 'moved':
                    row['leaders'][1] = 3
                if case == 'schedule':
                    row['asked'] = row['leaders'] = [2, 3]
                if case == 'changed':
                    row['client'] = 'fcstor003'
                if case == 'load':
                    row['load'] = dict(cfg['load'], seconds=7)
                if case == 'build':
                    row['commit'] = 'b'*40
                if case == 'rounded':
                    del row['elapsed_ns']
            line = json.dumps(row).encode()
            samples[tag] = dict(row_sha256=sha(line), logs=logs)
            lines.append(line)
    if case == 'missing':
        lines.pop()
    if case == 'duplicate':
        lines[-1] = lines[0]
    (root / 'rows.jsonl').write_bytes(b'\n'.join(lines))
    raw = json.dumps(plan).encode()
    (root / 'receipt.json').write_bytes(raw)
    return sha(raw) if case != 'pin' else '0'*64


class Comparison(unittest.TestCase):
    def test_summary_rounds_away_excess(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture(Path(tmp), 'over')
            summary = subprocess.check_output([sys.executable, str(Path(__file__).with_name('apply_wait.py')),
                                               '--summary', str(Path(tmp) / 'rows.jsonl')], text=True)
            self.assertIn('split/together 1.2\n', summary)

    def test_cli(self):
        cases = dict(equal=(0, '6/5'), over=(1, '9601/8000'), inverted=(1, '2'), medians=(0, '3/5'))
        cases.update({'stamp-mixed': (0, '6/5'), 'all-stamped': (0, '6/5')})
        for case in ('stamp-duplicate stamp-device stamp-auto stamp-precision stamp-date stamp-zone '
                     'stamp-space stamp-suffix stamp-stale booking overlap fabric reuse absent hash stale partial worker lost moved schedule '
                     'changed load build rounded missing duplicate pin').split():
            cases[case] = (2, 'WITHHOLD')
        for case, (code, text) in cases.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run([sys.executable, str(Path(__file__).with_name('compare.py')),
                                         tmp, fixture(Path(tmp), case)], capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assertIn(text, result.stdout)


if __name__ == '__main__':
    unittest.main()
