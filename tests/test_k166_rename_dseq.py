#!/usr/bin/env python3
"""K166: server_raft_host_rename_at bumps the destination lane dseq and stamps the destination lane row whenever the two parents are two
directories (source-line check; the live reproducer is scripts/evidence/k166/rename_into_rmdir.py, run on Linux).

Two directories whose lane rows share a shard (for example inode numbers sharing their low 12 bits, which is sufficient, not necessary) are still two rows. `two_dseq` and the stamp merge
must test `same` first; without it `mv A/x B/x` bumped only A's dseq, and an rmdir of B whose witnesses predate the rename committed over x.
Mutants (the old lines, and each half of the new ones dropped) must fail the check."""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / 'src/server/raft_host.c').read_text()
T = re.compile(r'two_dseq\s*=\s*!same\s*\|\|\s*!\(\s*ssh\s*==\s*dsh\s*&&\s*s_lane\s*==\s*d_lane\s*\)\s*;')
S = re.compile(r'if\s*\(\s*same\s*&&\s*stamp_src\s*&&\s*stamp_dst\s*&&\s*ssh\s*==\s*dsh\s*&&\s*s_lane\s*==\s*d_lane\s*\)\s*stamp_dst\s*=\s*0\s*;')


def body_of(s):
    a = s.index('\nvoid server_raft_host_rename_at(')
    return s[a:s.index('\n}\n', a)]


def check(s):
    b = body_of(s)
    bad = []
    if len(T.findall(b)) != 1: bad.append('two_dseq is not `!same || !(same shard and lane)` exactly once')
    if len(S.findall(b)) != 1: bad.append('the stamp_dst merge is not guarded by `same` exactly once')
    if len(re.findall(r'(?m)^[^"\n]*(?<!\.)\btwo_dseq\s*=(?!=)', b)) != 2: bad.append('two_dseq assignments are not the initialiser and one computation')
    return bad


bad = check(SRC)
assert not bad, bad
mutants = {
    'old two_dseq': (SRC.replace('two_dseq = !same || !(ssh', 'two_dseq = !(ssh', 1), 'two_dseq'),
    'old stamp merge': (SRC.replace('if (same && stamp_src && stamp_dst', 'if (stamp_src && stamp_dst', 1), 'stamp_dst'),
    'two_dseq only when lanes differ': (SRC.replace('two_dseq = !same || !(ssh == dsh && s_lane == d_lane)', 'two_dseq = !same || s_lane != d_lane', 1), 'two_dseq'),
}
for why, (text, want) in mutants.items():
    assert text != SRC, 'mutant did not apply: ' + why
    assert any(want in g for g in check(text)), 'mutant survives: ' + why
print('K166 rename dseq: both lines test `same`; %d mutants killed PASS' % len(mutants))
