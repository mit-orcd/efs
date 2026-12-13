# K367 / K342: seven-mount natural-election measurement, stamped builds (2026-12-12)

Purpose: K367 (leader passes, elections) and K342 (fsync() EIO). Verdict: measurement only, no release gate claimed;
K21-suites FAIL in 18 of the 24 stamped runs.

- [k367-stamp-final](k367-stamp-final-20261212.md): 24 stamped runs, elections, KV-lock holder, flush parts, EIO.
- [k367-fail-table](k367-fail-table-20261212.md): every failing suite case in those runs.
- [k342-eio-table](k342-eio-table-20261212.md): the 31 earlier runs' EIO lines, classified.

Source: devel d31846b2c plus measurement commits on claude/k367-stamps (never merge): 031622dd6, 6b2af513e, 174d13b6a
(s17, 12 runs), 17adf67b0fcb (s17b, 12 runs). The 31 earlier runs: a8edc6416c93 (devel) and 1478e715e48a (K342 part B).
Environment: intel1 (Rocky 10.3, 6.12.0-264.22.1.el10_3, 8 CPUs), one NVMe XFS /data1 holding all three members'
Raft logs and stores, 3 members, 7 FUSE mounts, TCP, libfuse 3.18.3, tests/faults/efsd, EFS_RAFT_OBS=1.

Reproduce (in screen on the host, data volume mounted and writable):

    make EFS_FUSE_PREFIX=/data1/efs/libfuse/3.18.3 tests/faults/efsd efs-fuse efs-mgmt
    KEEP_ALL=1 EFS_RAFT_OBS=1 bash scripts/evidence/k300/one_member.sh 12 <logdir> k367=<tree>

Checks: summary.txt VERDICT lines; the stamped telemetry lines named in the notes. Run directories and mounts are removed
by the script. Raw logs: intel1:/data1/efs/logs/k300/ (s11* s12 s13* s17-k367 s17b-k367), kept while K367/K342 are open.
Analysis used session scripts that are not committed; the counts are reproducible from the log lines named.
