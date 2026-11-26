# K173: each drain rule of scripts/d4_progress.py removed or bent, one at a time,
# in a temporary copy; an assertion of tests/test_d4_driver.py must fail for
# every one (a crash does not count).
# `python3 scripts/evidence/k173/mutate_driver.py` from the repository root.
# Exit 1 if a mutation survives.
import shutil, subprocess, sys, tempfile
from pathlib import Path

STOPPED = '    elif rises[-1] < t - COMPACT_FLAT_S:\n'
EARLY = '    elif anchor is None:\n'
MUTATIONS = {
    'boot_id filter': ("if ix['boot_id'] == now['boot_id']:", 'if True:'),
    'within-run clause': ('rises[-1] < max(start, t - COMPACT_FLAT_S)', 'rises[-1] < t - COMPACT_FLAT_S'),
    'leader equality in _rises': ("prev and p['leaders'] == prev['leaders'] and", 'prev and'),
    'any fall counts': ('if anchor[1] - work >= min(COMPACT_FALL, anchor[1]):', 'if work < anchor[1]:'),
    'fall of 10 even with fewer left': ('>= min(COMPACT_FALL, anchor[1]):', '>= COMPACT_FALL:'),
    'leaderless group ignored': ("p and PACK_GROUPS <= set(p['led']) and", "p and p['led'] and"),
    'no stopped route': (STOPPED, '    elif False:\n'),
    'stopped timed from the first comparison': (STOPPED, '    elif anchor and anchor[0] < t - COMPACT_FLAT_S:\n'),
    'stopped includes the 150th second': (STOPPED, '    elif rises[-1] <= t - COMPACT_FLAT_S:\n'),
    # (a) read as "never moved": a move in the first 30 s holds the drain until it is stopped.
    '(a) only when no file moved at all': (EARLY, '    elif anchor is None and rises and rises[-1] >= t - COMPACT_FLAT_S:\n'
                                           '        why = "compaction not progressing"\n' + EARLY),
}

root, tmp = Path(__file__).resolve().parents[3], Path(tempfile.mkdtemp(prefix='k173-mutate-'))
green = []
try:
    for d in ('scripts', 'tests'):
        shutil.copytree(root / d, tmp / d, symlinks=True)
    driver = tmp / 'scripts/d4_progress.py'
    good = driver.read_text()
    for name, (old, new) in MUTATIONS.items():
        assert good.count(old) == 1, f'{name}: the line to mutate is not in the driver exactly once'
        driver.write_text(good.replace(old, new))
        r = subprocess.run([sys.executable, 'tests/test_d4_driver.py'], cwd=tmp, capture_output=True, timeout=60)
        red = r.returncode != 0 and b'AssertionError' in r.stderr
        print(f'{name}: {"red" if red else "SURVIVED (rc=%d)" % r.returncode}')
        if not red:
            green.append(name)
finally:
    shutil.rmtree(tmp)
sys.exit(1 if green else 0)
