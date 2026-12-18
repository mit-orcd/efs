"""Opt-in public Raft counter regression on the count-only pin."""
import os
import subprocess
import tempfile
from pathlib import Path
from run import COUNT, FLAGS, HERE, SOURCES, digest, git, require

work = Path(tempfile.mkdtemp(prefix='k399-membership-'))
print(work, flush=True)
archive = git('archive', COUNT, 'include', *SOURCES[:-1])
subprocess.run(['tar', '-xf', '-'], cwd=work, input=archive, check=True)
test = work / SOURCES[0]
text = test.read_text()
anchor = 'static int run_unmatched(void)'
first = '        RUN(test_wall_heartbeat_coarse_pump);'
require(text.count(anchor) == text.count(first) == 1, 'selector')
text = text.replace(anchor, (HERE / 'membership.inc').read_text() + '\n' + anchor)
test.write_text(text.replace(first, '        RUN(test_k399_membership);\n' + first))
(work / 'disabled_ts.c').write_text(
    '#include "efs/log_ts.h"\nint efs_log_timestamps_enabled(void){return 0;}\n')
subprocess.run(FLAGS + SOURCES + ['-o', 'counter'], cwd=work, check=True)
print(COUNT, 'binary', digest(work / 'counter'), 'fixture', digest(test), flush=True)
for case in ('test_no_quorum_is_counted', 'test_k399_membership'):
    log = work / (case + '.txt')
    with log.open('wb') as out:
        rc = subprocess.run(['./counter', case], cwd=work, stdout=out, stderr=subprocess.STDOUT,
                            env={'PATH': os.environ['PATH']}, timeout=30).returncode
    print(case, 'exit', rc, digest(log))
    for row in log.read_text().splitlines():
        if row.startswith(('cell ', 'CONTROL', 'FAIL ', 'test_raft:')):
            print(row)
    if rc:
        raise SystemExit(rc)
