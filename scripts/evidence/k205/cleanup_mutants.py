#!/usr/bin/env python3
"""K205: each new branch of the revoke cleanup stage, broken in a copy of src/common/session_revoke.c, is refused by a
unit test. Run from anywhere: python3 scripts/evidence/k205/cleanup_mutants.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
source = (root / 'src/common/session_revoke.c').read_text()
PARALLEL, CLI = 'test_session_revoke_parallel.py', 'test_session_cleanup_cli.py'
MUTANTS = [
    ('a refused shard stops the stage', PARALLEL,
     '        } else if (rc != SESS_REFUSED) {\n', '        } else {\n'),
    ('a refused shard ends its unit', PARALLEL, '            held = SESS_REFUSED;\n', '            return SESS_REFUSED;\n'),
    ('later refusals are waited for', PARALLEL,
     'int once = __atomic_load_n(&st->refused, __ATOMIC_RELAXED) != 0;', 'int once = 0;'),
    ('an uncertified BUSY goes on', PARALLEL,
     'if (rc != EFS_ERR_BUSY || r->rc != EFS_ERR_BUSY || !*last_wait_reason)', 'if (rc != EFS_ERR_BUSY)'),
    ('no answer after a certified wait is a refusal', PARALLEL, ' || r->rc != EFS_ERR_BUSY ||', ' ||'),
    ('an uncertified BUSY keeps the certified wait', PARALLEL,
     '            if (rc==EFS_ERR_BUSY) last_wait=0; /* uncertified: the step may have applied */\n', ''),
    ('a hard failure does not stop', PARALLEL, '    st->stop |= stop;\n', ''),
    ('only the cleanup stage stops', PARALLEL, '    st->stop |= stop;\n', '    st->stop |= stop && st->cleanup;\n'),
    ('a later refusal replaces the first', PARALLEL, 'stop ? st->stop : st->rc != EFS_OK', 'stop ? st->stop : 0'),
    ('a stop does not replace a refusal', PARALLEL, 'stop ? st->stop : st->rc != EFS_OK', 'st->rc != EFS_OK'),
    ('the left shards are not recorded', PARALLEL,
     '            st->left[sh / 64u] |= 1ull << (sh % 64u);\n', ''),
    ('a stop after a certified wait keeps its reason', PARALLEL, '    if (stop && reason) {', '    if (0) {'),
    ('a stopping BUSY reports its reply salt', PARALLEL,
     'st->reason = stop ? 0 : reason ? reason : r->salt;', 'st->reason = reason ? reason : r->salt;'),
    ('shards left unfinished are not listed', PARALLEL,
     '            todo[units[i].word] |= units[i].mask & ~stage.visited[units[i].word];', ';'),
    ('a refused shard counts as unfinished', PARALLEL,
     '            __atomic_fetch_or(&st->visited[u->word], 1ull << b, __ATOMIC_RELAXED);\n            __atomic_store_n(&st->refused',
     '            __atomic_store_n(&st->refused'),
    ('the stop shard counts as unfinished', PARALLEL,
     '        todo[stopped / 64u] &= ~(1ull << (stopped % 64u)); /* the stop line names it */\n', ''),
    ('the first refused shard is printed twice', PARALLEL, ' && sh != res->shard)', ')'),
    ('once also returns on NOT_PRIMARY', CLI, 'if (once && !refused) {', 'if (once) {'),
    ('once repeats a certified refusal', CLI, 'if (once && !refused) {', 'if (once && refused) {'),
]


def run(test, text):
    with tempfile.TemporaryDirectory(prefix='efs-k205-mutant-') as d:
        d = Path(d)
        shutil.copytree(root / 'include', d / 'include')
        (d / 'src/common').mkdir(parents=True)
        mutated = d / 'src/common/session_revoke.c'
        mutated.write_text(text)
        env = dict(os.environ)
        if test == PARALLEL:
            (d / 'tests').mkdir()
            for name in (test, 'sanitize_env.py'):
                shutil.copy(root / 'tests' / name, d / 'tests' / name)
            script = d / 'tests' / test
        else:
            env['EFS_CLEANUP_CLIENT_SOURCE'] = str(mutated)
            script = root / 'tests' / test
        return subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=240)


def main():
    for test in (PARALLEL, CLI):
        base = run(test, source)
        assert base.returncode == 0, (test, base.stdout[-2000:], base.stderr[-2000:])
    survived = []
    for name, test, old, new in MUTANTS:
        assert source.count(old) == 1, (name, source.count(old))
        result = run(test, source.replace(old, new))
        output = result.stdout + result.stderr
        refused = result.returncode != 0 and 'error:' not in output  # a mutant that does not compile proves nothing
        why = next((line for line in output.splitlines() if 'ssert' in line and 'Error' not in line), '')[:150]
        print(f'{name}: {"refused" if refused else "SURVIVED"} by {test}: {why}', flush=True)
        if not refused:
            survived.append((name, output[-1500:]))
    assert not survived, survived
    print(f'k205 cleanup mutants: {len(MUTANTS)} of {len(MUTANTS)} refused PASS')


if __name__ == '__main__':
    main()
