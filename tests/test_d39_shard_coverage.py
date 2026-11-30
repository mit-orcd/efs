#!/usr/bin/env python3
"""Dispatch regression only: record real main/random loop; do not run the model.

The separate D39 model gate runs the workloads and negative controls. Here
unrelated test bodies are recording stubs and random_search records its inputs.
"""
import contextlib
import io
from collections import Counter
from unittest.mock import patch

import test_d39_model as D


def run(args):
    names, pairs = [], []

    def stub(fn):
        def record():
            names.append(fn.__name__)
        record.__name__ = fn.__name__
        return record

    tests = [fn if fn is D.random_interleavings else stub(fn) for fn in D.TESTS]

    def search(seed, n):
        pairs.append((seed, n))
        return dict.fromkeys(('faults', 'ops', 'restarts', 'handoffs', 'stale', 'busy'), 0)

    with patch.object(D, 'TESTS', tests), patch.object(D, 'SEEDS', 30), \
            patch.object(D, 'SHARD', (0, 1)), patch.object(D.M, 'random_search', search), \
            contextlib.redirect_stdout(io.StringIO()) as output:
        assert D.main(args) == 0, output.getvalue()
    return Counter(names), Counter(pairs), output.getvalue()


def check(seeds, count, selector=None):
    args = ['--seeds', str(seeds)] + (['-k', selector] if selector else [])
    names, pairs, _ = run(args)
    expected = Counter((seed, n) for seed in range(seeds) for n in (3, 4, 5))
    if selector and selector not in 'random_interleavings':
        expected.clear()
    assert pairs == expected, (pairs, expected)
    shard_names, shard_pairs = Counter(), Counter()
    for i in range(count):
        ns, ps, output = run(args + ['--shard', '%d/%d' % (i, count)])
        shard_names.update(ns)
        shard_pairs.update(ps)
        if not selector or selector in 'random_interleavings':
            assert 'random coverage:' in output
    assert shard_names == names, (shard_names, names)
    assert shard_pairs == pairs, (shard_pairs, pairs)
    assert all(n == 1 for n in shard_names.values())
    assert all(n == 1 for n in shard_pairs.values())
    return len(names), sum(name.startswith('neg_') for name in names), len(pairs)


def main():
    expected_names = [fn.__name__ for fn in D.TESTS]
    assert len(set(expected_names)) == len(expected_names)
    assert expected_names.count('random_interleavings') == 1
    ordinary, negatives, pairs = check(30, 3)
    assert ordinary == len(expected_names) - 1 and pairs == 90
    print('default: %d unique names (random dispatched per shard), %d negative controls, '
          '90 unique seed/topology pairs; shard union equals unsharded'
          % (len(expected_names), negatives))
    for seeds, count in ((7, 3), (2, 5), (0, 3), (1, 1)):
        check(seeds, count)
    for selector in ('random_interleavings', 'neg_', 'growth', 'no_such_test'):
        check(7, 3, selector)
    print('test_d39_shard_coverage: PASS (dispatch stub; --seeds and -k preserved)')


if __name__ == '__main__':
    main()
