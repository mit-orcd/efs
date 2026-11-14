#!/usr/bin/env python3
"""K136: the replica-identity verdict (k33_daemons.digest_verdict) on synthetic digests, and two mutants of it that
the same checks must kill: one ignores a key kind, one compares members whose applied indexes differ by one."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402


def dg(applied, **kinds):
    return {'applied': applied, 'commit': applied, 'kinds': {int(n[1:]): v for n, v in kinds.items()}}


def checks(verdict):
    same = {1: dg(9, k5=(2, 7), k54=(1, 3)), 2: dg(9, k5=(2, 7), k54=(1, 3)), 3: dg(9, k5=(2, 7), k54=(1, 3))}
    one_kind = {1: dg(9, k5=(2, 7), k54=(1, 3)), 2: dg(9, k5=(2, 7), k54=(1, 4)), 3: dg(9, k5=(2, 7), k54=(1, 3))}
    missing = {1: dg(9, k5=(2, 7), k54=(1, 3)), 2: dg(9, k5=(2, 7)), 3: dg(9, k5=(2, 7), k54=(1, 3))}
    moving = {1: dg(9, k5=(2, 7)), 2: dg(10, k5=(2, 8)), 3: dg(9, k5=(2, 7))}
    return [verdict(same)[0] == 'same',
            verdict(one_kind) == ('differ', [54]),
            verdict(missing) == ('differ', [54]),
            verdict(moving)[0] == 'wait']


def mutant_ignores_kind(ds):
    ds = {i: {**d, 'kinds': {kk: v for kk, v in d['kinds'].items() if kk != 54}} for i, d in ds.items()}
    return k.digest_verdict(ds)


def mutant_one_index_apart(ds):
    if len({d['applied'] for d in ds.values()}) > 1 and max(d['applied'] for d in ds.values()) - \
            min(d['applied'] for d in ds.values()) <= 1:
        ds = {i: {**d, 'applied': 0} for i, d in ds.items()}
    return k.digest_verdict(ds)


assert all(checks(k.digest_verdict)), checks(k.digest_verdict)
assert not all(checks(mutant_ignores_kind)), 'mutant: digest ignores a kind survived'
assert not all(checks(mutant_one_index_apart)), 'mutant: comparison with indexes one apart survived'
print('K136 digest verdict: PASS (2 mutants killed)')
