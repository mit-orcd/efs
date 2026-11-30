# ior scaling harness (D48 / H6)

Measures ior throughput against the member count, with N members on one host.
Page and results: `docs/status/2026-11/ior-scaling-baseline-20261124.md`.

- `scripts/evidence/ior/build_ior.sh TARBALL SHA256`: builds ior 4.0.0 under `$HOME/efs-tools/` with the MPICH of `~/anaconda3` (another MPI: see its header); refuses a tarball whose sha256 differs.
- `scripts/evidence/ior/ior_scaling.py run|summarize|selftest`: one run = fresh stores, N members on private loopback ports, one mount, easy write, easy read, hard write, hard read, unmount, stop. Writes `result.json`, the raw ior output, the member and client logs and 1 s CPU/disk/memory samples per run. `summarize` prints the median/min/max table and the D48 verdict (the median is higher at each step by more than the larger of the two run-to-run spreads, max minus min, at least three runs).
- `scripts/evidence/ior/disk_ceiling.sh EXISTING_PARENT SIZE`: fio ceiling of the backing directory, outside EFS.

The tree passed to `--tree` must be a production build from `git archive` (`make efsd efs-fuse efs-mgmt EFS_GIT_ID=...`), not the fault build. Run it in `screen`; never while another gate or measurement runs on the host (the harness records `uptime` and the gate processes with every run).

### Offline-reviewed lifecycle (November 25)

`--phase-deadline` defaults to 1800 seconds for the whole IOR phase, including
launching every job. One monotonic deadline is shared by all jobs. A failed or
timed-out phase stops the remaining phases and invalidates the run. Output goes
directly to retained per-job log files, so inherited pipes cannot strand an IOR
reader thread. Throughput uses parent-observed completion times (a conservative
lower bound); the obsolete overlap figure is no longer emitted.

Only process groups created by this harness with `start_new_session=True` are
signalled. IOR and timed-out helper commands get TERM/5 seconds then KILL/5
seconds; the daemon stop keeps its existing TERM/120 seconds, then KILL/5 seconds.
KILL is also sent to remaining group descendants after a leader exits. Mount
commands retain their 120/700-second start/stop limits, lazy-unmount helpers have
30 seconds, work-tree removal 120 seconds, and monitoring/log-reader joins 5
seconds. Other helper commands default to 30 seconds. Bounds are per owned
process/mount, so total cleanup depends on the configured counts. An unreaped
leader or cleanup error is recorded and prevents PASS; no process is discovered
by name for termination. Descendants that deliberately escape into another
session are outside this process-group ownership model (live qualification owed).

Cleanup attempts later stages even after failures and writes `result.json` with
`valid: false`. Failed runs retain their work tree; existing run directories are
never overwritten. To retry an invalid cell, use a new tag/output directory.
`--resume` skips only valid cells with identical comparison identity. Repeated
INT/TERM/HUP during final cleanup are deferred by temporarily ignoring them until
that bounded sequence ends; the original interruption still propagates.

Comparison identity now includes phase deadline and the harness SHA256, as well
as workload, transport, mount count, host, daemon arguments and executable hashes.
Old records lacking this identity are refused, not rewritten. Historical pages
remain historical evidence. No live measurement or Stage 3 acceptance follows
from these local checks.

```sh
python3 scripts/evidence/ior/ior_scaling.py selftest
python3 scripts/evidence/ior/test_validation.py
python3 scripts/evidence/ior/test_lifecycle.py
```

Closure correction: a successful signal or leader exit does not establish group
closure. Each TERM/KILL stage now shares its budget between leader reap and
`killpg(pgid, 0)` absence probes, spaced by at most 20 ms during cleanup only.
A group still present after the KILL deadline, or permission uncertainty, is an
error. Confirmed absence is retained on the owned Popen handle so later cleanup
never probes or signals a potentially reused group ID. Surviving jobs remain
tracked and cannot produce a successful phase or trigger tree deletion. A failed
pre-read unmount stops the phase loop before remounting or launching read work.

Disk-ceiling ownership correction: the argument is now an existing parent
directory (for example `/tmp`), never a reusable workload directory. The helper
creates an exclusive `efs-fio.XXXXXXXX` child with `mktemp -d`, reports its path,
and runs every fio job there. Successful cleanup removes only `ceil.*` inside
that owned child and then removes the empty child. A failed command or unexpected
remaining file leaves the child in place and reports its retained path. Existing
parent `ceil.*` files/directories are never fio targets or cleanup targets.
Historical commands/results remain unchanged; new runs use this explicit contract.
Offline control: `python3 scripts/evidence/ior/test_disk_ceiling.py` substitutes
a tiny stub executable; it never invokes real fio.

`run --set-env EFS_NAME=VALUE` (repeatable) sets trace switches for members and clients; the harness otherwise refuses inherited `EFS_*` variables. Each value is recorded in `result.json` under `efs_env`.

`run --readback` (off by default) acts only when ior itself fails a write phase
(not on a phase timeout or a cleanup failure). It mounts one more, fresh client,
records the phase's file sizes through it and runs the plain ior read of every
job's files through it; the outcome is under `readback` in `result.json`. The old
clients stay mounted during that read (a client with unresolved writes refuses
stop) and may still flush. It shows whether the files are readable at full size
and does not compare their content. The run stays invalid. Not yet run against a
live cluster.

`IOR=... MPIEXEC=... scripts/evidence/ior/k172_controls.sh OUT WORK ATTEMPTS RDMA_DEV|- NAME=TREE...`
runs the K171/K172 failing shape (6 members, 4 mounts x 4 tasks, easy 2 GiB per
task, hard 4000 segments, `--readback`; trace switches only through
`EXTRA='--set-env EFS_NAME=1 ...'`, the harness refuses inherited ones), one harness call per attempt,
alternating the named build trees, and deletes each attempt's work tree after
checking that no mount or process of it remains. A client that refused stop and
outlived its attempt is named in the attempt's `leftover-clients.txt` and ended
by its exact pid. Logs and results stay in `OUT`. Do not run commands whose own
text names `efsd`, `efs-fuse`, the ior binary or a sanitizer while an attempt is
timed: the foreign-process check matches them and drops the run.
