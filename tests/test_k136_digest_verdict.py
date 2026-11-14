#!/usr/bin/env python3
"""K136: the replica-identity verdict (k33_daemons.digest_verdict) on synthetic digests, and two mutants of it that
the same checks must kill: one ignores a key kind, one compares members whose applied indexes differ by one."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402


def dg(applied, **kinds):
    kk = {int(n[1:]): v for n, v in kinds.items()}
    return {'applied': applied, 'commit': applied, 'keys': sum(v[0] for v in kk.values()), 'kinds': kk}


def checks(verdict):
    same = {1: dg(9, k5=(2, 7), k54=(1, 3)), 2: dg(9, k5=(2, 7), k54=(1, 3)), 3: dg(9, k5=(2, 7), k54=(1, 3))}
    one_kind = {1: dg(9, k5=(2, 7), k54=(1, 3)), 2: dg(9, k5=(2, 7), k54=(1, 4)), 3: dg(9, k5=(2, 7), k54=(1, 3))}
    missing = {1: dg(9, k5=(2, 7), k54=(1, 3)), 2: dg(9, k5=(2, 7)), 3: dg(9, k5=(2, 7), k54=(1, 3))}
    moving = {1: dg(9, k5=(2, 7)), 2: dg(10, k5=(2, 8)), 3: dg(9, k5=(2, 7))}
    keys_only = {1: dg(9, k5=(2, 7)), 2: {**dg(9, k5=(2, 7)), 'keys': 3}, 3: dg(9, k5=(2, 7))}
    return [verdict(keys_only) == ('differ', ['keys total']),
            verdict(same)[0] == 'same',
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


def mutant_ignores_keys_total(ds):
    return k.digest_verdict({i: {**d, 'keys': 0} for i, d in ds.items()})


assert all(checks(k.digest_verdict)), checks(k.digest_verdict)
assert not all(checks(mutant_ignores_keys_total)), 'mutant: keys total ignored survived'

# A member that hosts the group and does not answer fails the check at the deadline (it is not left out), a
# member the server says does not host the group is left out, and one hosting member alone is not a comparison.
class FakeCluster:
    ports = {1: 0, 2: 0, 3: 0}


def run(answers):
    def fake(c, i, group, kind=None, after=''):
        a = answers[i]
        if isinstance(a, Exception):
            raise a
        return a
    def fake_pos(c, i, group):
        a = fake(c, i, group)
        return None if a is None else (a['applied'], a['commit'])
    real, real_pos, k.kv_digest, k.kv_position = k.kv_digest, k.kv_position, fake, fake_pos
    try:
        k.assert_replicas_identical(FakeCluster(), groups=(0,), timeout=0)
        return 'pass'
    except AssertionError as e:
        return str(e)
    finally:
        k.kv_digest, k.kv_position = real, real_pos


d9 = dg(9, k5=(2, 7))
assert run({1: d9, 2: d9, 3: d9}) == 'pass'
assert run({1: d9, 2: d9, 3: None}) == 'pass'
assert 'no answer from [3]' in run({1: d9, 2: d9, 3: RuntimeError('timed out')})
assert 'never settled' in run({1: d9, 2: None, 3: None})
# N2: a wait for a member that never answers is paced (backoff on a timed Event wait), not a spin of efs-mgmt processes.
calls = []
real_pos = k.kv_position
def counting_pos(c, i, group):
    calls.append(i)
    raise RuntimeError('timed out')
k.kv_position = counting_pos
try:
    k.assert_replicas_identical(FakeCluster(), groups=(0,), timeout=1)
    raise SystemExit('a silent member passed')
except AssertionError as e:
    assert 'no answer from' in str(e), e
finally:
    k.kv_position = real_pos
assert len(calls) <= 3 * 12 * max(1, k.SLOW), f'{len(calls)} position calls in one deadline: the wait spins'
assert not all(checks(mutant_ignores_kind)), 'mutant: digest ignores a kind survived'
assert not all(checks(mutant_one_index_apart)), 'mutant: comparison with indexes one apart survived'
print('K136 digest verdict: PASS (3 mutants killed, silent member loss refused)')
