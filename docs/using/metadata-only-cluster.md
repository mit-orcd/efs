# Run a metadata-only cluster

Use three members to try the namespace and Raft without a mount or fragment
stores. Pass `--metadata-only` to `efsd` when initializing the first member
and on every start. Each member needs one control directory. Omit all
fragment storage options.

Run from the build directory. This example uses TCP on one machine.
Set `A`, `B`, and `C` to distinct free loopback endpoints, such as
`127.0.0.1:24650`, `127.0.0.1:24651` and `127.0.0.1:24652`. Set `R` to a
private run directory on the data volume with three empty directories
`n1`, `n2` and `n3`. Keep the same addresses and paths on every restart.

On three machines use each member's reachable IPv4 address. The port can
be the same on each machine. Run each start and stop on the machine that
owns that directory. Set `export EFS_TRANSPORT=tcp` in each shell to use
TCP even when the machine has an RDMA interface. For a persistent screen
session run the foreground daemon inside it. The wrapper starts a background
process and returns. The first member runs `./efsd "$A" "$R/n1" --metadata-only
--discovery-port 0`. A joining member runs `./efsd --join "$A" --listen "$B"
"$R/n2" --metadata-only --discovery-port 0`. Substitute C and n3 on the third.
For foreground starts, send SIGTERM to the verified daemon PID and check
the exit record below. The wrapper's stop command needs its own PID file.

## Create once

Only the first member needs an identity before startup.

```sh
./scripts/server.sh init "$A" "$R/n1" --metadata-only --discovery-port 0
```

## Start or restart

Wait for each member to listen before starting the next. The other two use
the first member as their seed. Formation starts automatically.

```sh
./scripts/server.sh "$A" "$R/n1" --metadata-only --discovery-port 0
./scripts/server.sh "$B" "$R/n2" "$A" --metadata-only --discovery-port 0
./scripts/server.sh "$C" "$R/n3" "$A" --metadata-only --discovery-port 0
./efs-mgmt status "$A"
./efs-mgmt raft-status "$A"
```

Wait for `Fragments: metadata only` and `group 0 ready, group 2 ready`.
Each group should have a leader, three voters (`0x7` here) and a root.
**On the first start**, while all three members are up, complete formation
before stopping any of them. Wait for this command to return `rc=0`.

```sh
./efs-mgmt mkfs "$A"
```

Check `./efs-mgmt raft-status` at each endpoint. Wait for
`formation_complete=1` on all three members before stopping them. Both
leaders can appear before group 2 stores its membership record.

After an orderly stop during formation, a member can resume with group 2’s
record missing if group 0’s record matches its local membership exactly.
A missing group 0 record, an unreadable record or a conflicting membership
blocks the restart. Keep all three stores and the previous exit records
for diagnosis. Do not initialize the member again.

**On restart**, check a name by looking up the same parent and name. Its
inode number should match the one returned when it was created.

## List a directory

Use a directory inode (1 for the root) on a quiet cluster.

```sh
python3 scripts/meta-ls.py "$A" 1
python3 scripts/meta-ls.py --count "$A" 1
```

Each request continues with the previous page's source and cookie.
`entries` counts all returned names, including repeats. `distinct` counts
each name once. The pages do not form a snapshot. The management tool's
plain text cannot reliably represent names containing commas, line breaks
or the delimiter ` names=`. Check the exit status before using a listing.

## Measure empty files

Use a new test namespace. The first line writes 10,000 empty files into
ten directories. The second reads the same directories and checks each
distinct name against the plan. Both should print ten `plan ok` lines.

```sh
./efs-bench --meta-fill "$A" 1000 0 10000 4
./efs-bench --meta-fill "$A" 1000 0 10000 0
```

Directory capacity can be 1000, 50000 or 200000. Use a new aligned start
for another batch. For example, start at 10000 after this example. Set
the worker count to zero only for verification.

For per-operation timings, use a separate fixture. This test retains its
files and fails if a phase loses operations or runs into report pressure.

```sh
python3 tests/live/d173_bench_empty.py "$A"
```

Both benchmarks use the empty-inode CREATE reply. Neither queues a chunk
report when it creates an empty file. Supplying `--size` to `--meta` still
requires a cluster with fragment storage.

For a local baseline without client traffic or replication, point `D` at
a new empty directory on the assigned data volume, separate from all
member stores. This keeps the KV and Raft directories for inspection.

```sh
./efs-bench --bench meta --meta-storage "$D" --time 5 --skip-ceiling --keep
```

Compare single-entry and 32-entry appends in entries per second. The
batch latency measures all 32 entries together. Neither rate is a
replicated file creation rate.

## Stop and rejoin

Pause writers before stopping the cluster. Check each stop returned zero.
The record under each member's `mdraft/log/efsd.exit` should name that
process and show `outcome=orderly` and `metadata_persist=done`.

```sh
./scripts/server.sh stop "$R/n3"
./scripts/server.sh stop "$R/n2"
./scripts/server.sh stop "$R/n1"
```

Repeat **Start or restart** to bring all three back. For a single absence,
stop only member 3. The first two still form a quorum. Repeat just member
3's start line with its original directory. Check both groups again.

Use one directory per member. A quota suffix, multiple paths, fragment
writer settings, a separate metadata directory, profiling options and a join
from a full member are refused. A file-data request cannot store content
here. A mount is refused. Preserve the stores and logs if a stop reports a
durability failure.

## Evidence for developers

The harnesses in `scripts/evidence/d173-night/` expect a private source
checkout with a writable parent for logs, a verified `EFS_STORE_ROOT`, a
separate `TMPDIR` and `EFS_EVIDENCE_PORTS`. The launch controls use
`scripts/evidence/d173-night/part2.sh`. The restart and directory checks
use `scripts/evidence/d173-night/cycle.sh` and
`scripts/evidence/d173-night/lanes.sh`. Direct client checks use
`scripts/evidence/d173-night/direct.sh` and
`scripts/evidence/d173-bench/bench.py`. The interruption tests use
`scripts/evidence/d173-night/interrupt.sh`. Inspect each named verdict
in the output, including any skipped checks.

For a shared host, `scripts/evidence/d173-night/checks.py` records both
Make plans and runs a restricted set of unit checks. Its results table
lists omitted commands. It cannot certify a full release run.
