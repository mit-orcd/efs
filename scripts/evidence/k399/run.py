"""Opt-in K399 red reproducer. Keep scratch logs and propagate the native failure."""
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

BASE = '331814ec49f9b1338c39d8cfdb2b57fe47ef1b8c'
COUNT = 'b3f7e539cf0793addeeddeb14bbca0f4955c7bb9'
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCES = ['tests/test_raft.c', 'src/raft/raft.c', 'src/raft/raft_mem.c',
           'src/common/batch_obs.c', 'src/common/telemetry.c', 'disabled_ts.c']
FLAGS = ['cc', '-std=gnu11', '-O0', '-g', '-pthread', '-Iinclude']
CASE = 'test_k399_tagged_progress'


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def require(ok, message):
    if not ok:
        raise SystemExit('Control mismatch: ' + message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(pin, scratch, fixture):
    work = scratch / pin[:9]
    work.mkdir()
    archive = git('archive', pin, 'include', *SOURCES[:-1])
    subprocess.run(['tar', '-xf', '-'], cwd=work, input=archive, check=True)
    (work / SOURCES[0]).write_text(fixture)
    (work / 'disabled_ts.c').write_text(
        '#include "efs/log_ts.h"\nint efs_log_timestamps_enabled(void){return 0;}\n')
    subprocess.run(FLAGS + SOURCES + ['-o', 'test399'], cwd=work, check=True)
    log = work / 'result.txt'
    with log.open('wb') as out:
        rc = subprocess.run(['./test399', CASE], cwd=work, stdout=out,
                            stderr=subprocess.STDOUT, timeout=30).returncode
    print(pin, 'rc', rc, 'binary', digest(work / 'test399'), 'log', digest(log))
    rows = log.read_text().splitlines()
    for line in rows:
        if line.startswith(('K399 ', 'applied ', 'replacement ', 'FAIL ', 'test_raft:')):
            print(line)
    require(rc == 1 and rows[-1:] == ['test_raft: 6 failure(s)'], str(log))
    errors = [line.split(': ', 1)[-1] for line in rows if line.startswith('FAIL ')]
    require(errors == ['K399 step down by W', 'K399 replacement elected before healing',
                       'K399 step down by W'] * 2, 'unexpected native failures')
    for mode in range(2):
        for cut in range(3):
            require(rows.count(f'K399 mode={mode} cut={cut} old=0 W=8 role=2 term=1->1') == 1,
                    f'mode {mode} cut {cut}')
        for tag, leader, term, mask, count in [('H', 0, 1, 7, 3), ('S', 0, 1, 5, 1), ('R', 1, 2, 6, 1)]:
            prefix = f'applied mode={mode} tag={tag} leader={leader} term={term} mask={mask} ix='
            require(sum(row.startswith(prefix) for row in rows) == count, prefix)
        for cut, next_id in [(1, -1), (2, 1)]:
            prefix = f'replacement mode={mode} cut={cut} next={next_id} '
            require(sum(row.startswith(prefix) for row in rows) == 1, prefix)
    return rc


def main():
    scratch = Path(tempfile.mkdtemp(prefix='k399-'))
    print(scratch, flush=True)
    # Use the same native harness in both trees. The other pin adds a separate test.
    test = git('show', BASE + ':tests/test_raft.c').decode()
    anchor = 'static int run_unmatched(void)'
    first = '        RUN(test_wall_heartbeat_coarse_pump);'
    require(test.count(anchor) == test.count(first) == 1, 'test selector')
    fixture = test.replace(anchor, (HERE / 'tagged.inc').read_text() + '\n' + anchor)
    fixture = fixture.replace(first, f'        RUN({CASE});\n' + first)
    rc = run(BASE, scratch, fixture)
    delta = git('diff', '--numstat', BASE, COUNT, '--', 'include', *SOURCES[1:-1])
    print(delta.decode(), end='')
    require(delta.decode().splitlines() == [
        '0\t12\tinclude/efs/network_internal.h',  # unused by these sources
        '2\t0\tinclude/efs/raft.h', '51\t0\tsrc/raft/raft.c'
    ], 'count-only dependencies')
    return run(COUNT, scratch, fixture) or rc


if __name__ == '__main__':
    raise SystemExit(main())
