# 1.0.1 user pages: corrections and a run of the changed commands (Dec 28)

**Purpose:** fix statements in pages users follow that the released build does not bear out, and run every changed command
block once. **Verdict: PASS** for the blocks as committed at `1a05dc50cb95` (unchanged since), one run each with the
substitutions below, after two faults that the first run showed. Not a release gate.

**Build:** `v1.0.1-alpha` (`156e831bb7bd`), `make efsd efs-fuse efs-mgmt efs-bench` with the private libfuse 3.18.3
(`io_uring=no`). **Host:** fcstor003 (shared with other sessions' tests), three servers and two mounts on it, TCP loopback,
stores under `/data1/01`, plain build, default quotas.

**Reproduce:** [scripts/evidence/docs101/run_pages.py](../../../scripts/evidence/docs101/run_pages.py) builds the run script
from the pages at a commit; its header gives the steps and every change from the page text (ports, mount directory,
placeholders). Nothing is removed afterwards.

**Not as written:** the tracker forbids ports 17000-17999 (P17K) and keeps mounts under `/tmp/efs/mounts/<run>`
(CLIENT-OK), so ports 1743x ran as 4743x, and quickstart's `mnt="${EFS_DEMO_ROOT:?...}/mnt"` and step 3's client stop used a
mount directory there. Those two literal forms did not run.

## First run (`c9cb951ae612`)

| Command | Result |
|---|---|
| quickstart steps 1-3 | exit 0, with the substitutions above |
| `efs-bench ... --size 256M --workers 1`, then `--read` | **both FAIL** (`rc=-1`, exit 1); the write stopped at 260,046,848 bytes (248 MiB) |
| `grep -E '^efs-fuse daemon pid=\|^session uuid=' LOG` | **printed nothing**: each log line starts with a time |

The pages were changed to 128M and to a `grep` without anchors, then everything ran again.

### Why the page says 128M and not 256M

256M was ordered and run first: `./efs-bench 127.0.0.1:47432 --size 256M --io-size 4M --workers 1 --id 170` on the release
build (`156e831bb7bd`, fcstor003) **failed** with `rc=-1` after 260,046,848 bytes, and the `--read` after it failed too.
The [K578 page](k578-efs-bench-limit-20261226.md) records exit 0 for `--size 256M --workers 1` on fcstor012 with build
`24adeffd6e5c`. Both stand: one run each, different host and build; why they differ was not examined. 256M is therefore not a
size to recommend; 128M passed once, write and read. 256M was not run a second time.

## Second run (`1a05dc50cb95`)

| Step | Observed |
|---|---|
| quickstart steps 1-3 | exit 0; `status` `Cluster state: OK`, `Protection: full`; `cat` printed `hello`; each server `stopped, orderly` |
| benchmarks, 128M | write and read `BENCH_OK` |
| saved pair | one `daemon pid=` line and one `session uuid=` line |
| **forced:** `kill -9` of that mount's process while a writer held a file open | `stat`: `Transport endpoint is not connected` |
| mount again | the log then holds three sessions of this mount point (both runs' included) |
| proof | `ps -p` of the old pid: nothing (exit 1); `raft-rights-holder`: `owner uuid=` the saved UUID, `phase=exclusive`; `raft-append-holders`: no holder |
| fence | `status=0 rc=0`, exit 0; another mount then appended and `fsync`ed; size 1, so the 4096 unstored bytes were lost |
| one server stopped | `Protection: DEGRADED: node 3 is not up, ... (0 chunks and 0 packed segments marked degraded)`, exit 1; `full` again after the start |
| `efs-fuse ... -o io_uring` | refused with the `io_uring=no` message, exit 1 |
| step 2 again with no server running | `client.sh`: `ERROR: efs-fuse failed rc=1`, block exit 1; the mount directory stayed empty (no `world.txt`) |

## Not covered

- The order of step 7 before step 8 of the upgrade steps (fence before mounting again) was not run; the run mounted first and used the listed pairs.
- The upgrade steps were not run as an upgrade from 1.0 (the release notes record that test).
- Proof with a lost log or a lost host, a `-f` mount and a log shared by `EFS_FUSE_LOG`: read from source only.
- That a mount with another build is accepted: read from the source (`include/efs/protocol.h`, the client hello has no build).
- P10 and P52: changed to match the 1.0.1 release notes; their tests were not run again.
- `Protection: LOST`, `server.sh stop` exits 1, 3 and 4, and `io_uring=unknown`: read from source.
- `raft-append-holders` naming a holder: the forced case held no open append, so it listed none.

## Outputs and leftovers (fcstor003, all kept)

- `~/orcd/scratch/efs/816bcbc2-docs101/`: source, build, `run.log` (first run), `run2.log` (second), `neg.log`.
- Stores: `/data1/01/816bcbc2-docs101/efs-demo.qS17LS`, `/data1/01/816bcbc2-docs101/efs-demo.p9C2ZK`.
- `/tmp/efs/mounts/816bcbc2-docs101/`: mount directories and mount logs. No daemon or mount left; hold released.

## Second change: the README opening, 1.0.1 as the reference

Ordered after fable reported the user's "Yes, rewrite". No file renamed; release notes untouched; no run (no command block
added). Line numbers are of [alpha 1.0.1 notes](../../release-notes/alpha-1.0.1.md) unless marked 1.0
([alpha 1.0 notes](../../release-notes/alpha-1.0.md)).

| Sentence in `README.md` | Line in the notes |
|---|---|
| Alpha 1.0.1, tag `v1.0.1-alpha`; disposable data on a trusted network | 3 |
| Power loss and host failure were not tested | 90 |
| The release tests did not pass as a whole | 441-442 (also D224) |
| Upgrading: stores stay; all change together, no rolling upgrade | 11 |
| ... no supported way back | 88 |
| ... tested over TCP, not over RDMA | 23-24 |
| Known limits of 1.0.1 and of 1.0 | 245; 1.0: 35 |
| As in 1.0: 3 to 16 servers over TCP or RDMA; small files packed; `.efs` commands | 1.0: 16-18 |
| ... the 1.0.1 release suites ran with three servers, some single tests with more | 466-467 |
| ... no protection against the loss of two | 1.0: 41 (L1) |
| ... daemon ports have no authentication | 1.0: 85 (L22) |
| ... servers added online, not removed | 1.0: 45 (L5) |
| Tested: commit `e94194048dd9`, December 27 and 28; the tag differs in documents only | 441; 4-5 |
| Every part ran; part 4 `close()` `EIO`; part 7c five `O_TRUNC` opens `EBUSY`, four allowed; released as known limits | 441-446 |
| Part 5: all groups passed, the card check failed; the one group passed again on the named card | 447-448 |
| Not tested: power loss, host failure, upgrade over RDMA; six and nine servers left out | 467-468 |

The sentences marked 1.0 are not in the 1.0.1 notes, which take 1.0's scope over ("as with alpha 1.0", line 3-4). The two
links to `quick start` and the upgrade steps say what those pages hold, not a claim about the release.
