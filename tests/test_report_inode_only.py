#!/usr/bin/env python3
"""K106 round 8 (Part B, case 4): what a late first copy of an inode-only REPORT does at the apply layer.

An inode-only REPORT carries no chunk record (count 0) and one or more struct efs_ino_size_rec (ino, size, mtime, flags, atime).
The host's REPORT apply (server_raft_host_report, src/server/raft_host.c) reads those records in ONE place: the size lookup of a
CHUNK record of the same inode (`new_size` of host_pub_pack). Nothing else in the function reads a size record: no mtime, atime
or flags field, no proposal made from one. So a first copy that executes late, after a truncate, applies nothing: it cannot
raise the size back or move the mtime. A size that does ride with a chunk record is judged with that record (chunk CAS,
late_image, K122), not here.
This is a source-structure check of the real function (the host needs a Raft group to run). It fails if a second use of the
size records appears, with a mutated copy of the function as the control. Usage: test_report_inode_only.py (about 0.1 s)."""
import re, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
src = (root / 'src/server/raft_host.c').read_text()

def body(text):
    a = text.index('\nvoid server_raft_host_report(const struct efs_chunk_rec *recs')
    a = text.index('{', a)
    return text[a:text.index('\n}\n', a)]

def check(fn):
    """Returns a list of problems."""
    bad = []
    uses = [l.strip() for l in fn.split('\n') if re.search(r'\birecs\b|\bino_count\b', l)]
    allowed = ('host_fwd_report(h, recs, count, irecs, ino_count', 'efs_telemetry_log(0, "raft-host: report count=%u ino_count=%u',
               'count, ino_count);', 'for (j = 0; j < ino_count && irecs; j++) {', 'if (irecs[j].ino == recs[i].ino) {',
               'sz = irecs[j].size;')
    for u in uses:
        if not any(u.startswith(a) for a in allowed):
            bad.append('unexpected use of the size records: ' + u)
    if not any(u.startswith('sz = irecs[j].size;') for u in uses):
        bad.append('size lookup not found: the check is stale')
    # the lookup sits inside the per-chunk loop
    lk = fn.index('for (j = 0; j < ino_count && irecs; j++)')
    loop = fn.rindex('for (i = 0; i < count', 0, lk)
    if 'for (i = 0; i < count && rc == EFS_OK; i++) {' not in fn[loop:loop + 60]:
        bad.append('the size lookup is not in the per-chunk loop')
    for f in ('mtime', 'atime', 'EFS_INO_REC_F_TIMES', 'efs_ino_size_rec'):
        if re.search(r'\b' + f, fn):
            bad.append('the REPORT apply mentions ' + f)
    return bad

fn = body(src)
bad = check(fn)
assert not bad, bad
mut = fn.replace('sz = irecs[j].size;', 'sz = irecs[j].size; (void)irecs[j].mtime;', 1)
assert check(mut), 'control: a use of the mtime field must be found'
mut = fn.replace('    uint8_t need[HOST_NGROUPS];', '    if (count == 0 && irecs) sz = irecs[0].size;\n    uint8_t need[HOST_NGROUPS];', 1)
assert check(mut), 'control: a second read of the size records must be found'
print('REPORT inode-only record: the host reads the size records only as new_size of a chunk record of the same inode; '
      'a late inode-only REPORT applies nothing PASS')
