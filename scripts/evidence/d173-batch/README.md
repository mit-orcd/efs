# Reproduce the D173 durable batching measurements

See the [measurements and conclusions](../../../docs/status/2026-12/d173-durable-batching-20261230.md).
Use three reserved Linux VMs with little-endian 64-bit userspace, Python 3.9+
and the EFS build prerequisites. Use the metadata-only setup and a fresh,
independent directory on each member for each run. Leave existing stores alone.
One member per VM. The benchmark and management clients run on VM 1.
The capture assumes fresh logs, one term per group, three fixed voters, no
snapshots, no rotation and no I/O error. Check formation and terms before
and after. Discard incomplete captures. This is a bounded lab instrument.

## Build

Run from a checkout containing these scripts. Choose either `durable` or
`window` for RUN. The tested source is the same in both. The second build
also records successful calls to send a nonempty AppendEntries window.
D and R must be unused. Set H to each reserved SSH name in turn.
Set N to 1, 2 or 3 respectively.

```sh
BASE=ce51d953cc8b442f24e49ac7fbd24e44137b9c35
P=scripts/evidence/d173-batch
D=/data1/efs/src/7bda96a88c-astra/$RUN-20261230
R=/data1/efs/runs/astra-meta-efs/$RUN-20261230
case "$RUN" in
    durable) PROBE=; STAMP=15:01 ;;
    window) PROBE=--send; STAMP=15:12 ;;
    *) exit 1 ;;
esac
ssh "$H" "mkdir '$D' '$R' && mkdir '$R/n$N'"
git archive "$BASE" Makefile src include deps scripts |
    ssh "$H" "cd '$D' && tar -xf -"
ssh "$H" "cd '$D' && python3 - $PROBE && timeout 270 make -j2 EFS_GIT_ID=ce51d953cc8b EFS_GIT_BRANCH=astra/meta-102 EFS_GIT_DESCRIBE=d173-$RUN-observation EFS_BUILD_TIME=2026-12-30T${STAMP}:00Z efsd >'$R/build.log' 2>&1 && sha256sum efsd" < "$P/instrument.py"
```

Use the existing benchmark built with `make -j2 efs-bench` at
`6a2dad324e574eaa115bd15f35281ec0174c5f0c` and `efs-mgmt` from
`7bda96a88c8dcd7b65858bdf031b5e9f8768fb30`. The two commits have the same
member logic as BASE. The instrumentation script operates only on an unpacked
source tree. The 524,288 event slots use up to 32 MiB per member. Each slot
has eight 64-bit fields. A monotonic timestamp and an atomic counter reserve a
record. The server writes events.bin at orderly shutdown after worker teardown.

## Run each cluster

Set D, R and N on each VM as above. Set A, B and C to the reserved addresses
with port 24261. The measured addresses were 192.168.2.11, .12 and .13.
Ensure the port is free. Initialize on VM 1 only. Run the start block on
1, then 2, then 3, waiting for the listener between starts.

```sh
cd "$D"
export EFS_TRANSPORT=tcp
if [ "$N" = 1 ]; then
    ./efsd --init-cluster "$A" "$R/n1" --metadata-only --discovery-port 0
    set -- "$A"
elif [ "$N" = 2 ]; then
    set -- --join "$A" --listen "$B"
else
    set -- --join "$A" --listen "$C"
fi
D173_EVENTS="$R/events.bin" EFS_BATCH_OBS=1 screen -dmS "astra-$RUN-n$N" sh -c '
    echo $$ > "$1"
    log=$2
    shift 2
    exec ./efsd "$@" >>"$log" 2>&1
' sh "$R/n$N.pid" "$R/n$N.log" "$@" "$R/n$N" --metadata-only --discovery-port 0
```

Run the following on VM 1 with the two tools on PATH, once per fresh cluster.
For the second arm both clients must have separate identities. The default
benchmark gives each process its own identity.
Check `formation_complete=1`, both groups ready and voters `0x7` on all three.
Before each fill confirm each member is below 3 GB RSS. Capture stdout and
stderr separately for each client, including its monotonic start and elapsed
seconds. Each fill and check must exit zero with one `plan ok` per directory.
For two clients divide 10,000 by latest finish minus earliest start on VM 1.

```sh
export EFS_TRANSPORT=tcp
efs-mgmt mkfs "$A"
for h in "$A" "$B" "$C"; do
    efs-mgmt status "$h"
    efs-mgmt raft-status "$h"
done
fill() { timeout "$1" efs-bench --meta-fill "$A" 1000 "$2" "$3" "$4"; }
if [ "$RUN" = durable ]; then
    fill 540 0 10000 4 && fill 45 0 10000 0
    fill 270 10000 10000 16 && fill 45 10000 10000 0
    fill 270 20000 10000 32 && fill 45 20000 10000 0
    fill 260 30000 1000 1 && fill 45 30000 1000 0
elif [ "$RUN" = window ]; then
    export EFS_OPID_STATS=1
    fill 270 0 10000 32 && fill 270 0 10000 0
    fill 270 10000 5000 16 > "$R/pairA.log" 2>&1 &
    a=$!
    fill 270 15000 5000 16 > "$R/pairB.log" 2>&1 &
    b=$!
    wait "$a"
    wait "$b"
    fill 270 10000 10000 0
fi
sleep 30
for g in 0 2; do
    for h in "$A" "$B" "$C"; do efs-mgmt kvdigest "$h" "$g"; done
done
```

Check equal applied indices and per-kind digests in each group. Stop the
observation members in order 3, 2, 1. Verify the PID, executable and exact
store argument, then send TERM to that PID only. Check `efsd.exit` for
`outcome=orderly`, `rc=0` and `metadata_persist=done`. Require `d173 trace complete`
in each log, the reported count times 64 bytes, and the same SHA-256 on
both sides of the transfer. Retain directories, traces and logs.

## Analyze

Copy each R/events.bin into a local directory for that run as n1.bin,
n2.bin or n3.bin. Run from the checkout. Use a separate directory for each
run. Results overwrite derived tables only.

```sh
python3 -B "$P/test_analyze.py"
python3 -B "$P/analyze.py" "$DURABLE_CAPTURE"
python3 -B "$P/analyze.py" --window "$WINDOW_CAPTURE"
```

- `syncs.tsv` has every successful Raft log barrier, its prior and covered
  byte offsets, entry count and group:term:index list. Workers zero marks
  syncs with no measured file CREATE. Check total rows per node against
  the last batch observation's `sync` counter.
- `creates.tsv` has one row per name. Absolute timestamps ending in `_us`
  are local to the named leader, except enter, proposal, proposal return and
  verdict on the origin. Other timing fields are durations in microseconds.
  Blank fields avoid subtraction across clocks. In the second experiment
  `attempts` counts windows containing this entry queued to the first peer
  before its match proof. `extra_copies` counts both peers' queued copies
  in excess of one each. `queue_after_previous` can be negative if the
  sender queued the entry before processing a preceding match advance.
- `kv.tsv` gives records per logical KV barrier. A two-call barrier first
  covers `old_records` in the old WAL, then the remainder in the current WAL.
- `results.json` reports pooled and per-member distributions. In the second
  run, workers means workers **per client**. Quantiles use the median and
  nearest ranks for p95 and p99. No production files are patched or rebuilt.

## Follower investigation

[Results and proposals](../../../docs/status/2026-12/d173-follower-wait-20261230.md).
Use the same three VMs, addresses, ports, clients and setup as above.
Use the current scripts with the following variables **instead of** the
earlier build settings. The source archive and the output directories
are separate. Use a new directory for each repetition.

```sh
BASE=21d73e67bedd6e22a5b1278e59f71ba047da81b4
P=scripts/evidence/d173-batch
RUN=follower
D=/data1/efs/src/7bda96a88c-astra/follower-20261230
R=/data1/efs/runs/astra-meta-efs/$RUN-20261230
ssh "$H" "mkdir '$D' '$R' && mkdir '$R/n$N'"
git archive "$BASE" Makefile src include deps scripts |
    ssh "$H" "cd '$D' && tar -xf -"
ssh "$H" "cd '$D' && python3 - --follower && timeout 270 make -j2 EFS_GIT_ID=21d73e67bedd EFS_GIT_BRANCH=astra/meta-102 EFS_GIT_DESCRIBE=d173-follower-observation EFS_BUILD_TIME=2026-12-30T15:26:00Z efsd >'$R/build.log' 2>&1 && sha256sum efsd" < "$P/instrument.py"
```

Use the same start block and mkfs once. For the second cluster set
RUN=grouped, update R, create only R and its member directory, and reuse
the same D. Start only after stopping the first cluster. On both runs
verify that all three members agree on formation, leadership and voters
before the load. Use only these isolated test endpoints. Both fresh
elections in our run placed groups 0 and 2 on members 1 and 3. To place
both on 1 for the second test we ran `efs-mgmt raft-step-down "$C" 2 1`
once before any files, then allowed three seconds and checked readiness.
If placement differs, use the current leader for each required transfer.
No transfer during a measurement.

From member 1, save the agreed starting indices as ready.txt. Use the
`fill` shell function above. Keep stdout and stderr of each call. Require
zero exits and verify 10, 5 or 1 directories per client as appropriate.

```sh
export EFS_TRANSPORT=tcp EFS_OPID_STATS=1
for h in "$A" "$B" "$C"; do
    efs-mgmt raft-status "$h" |
        awk '/^  group [02] /{print $1,$2,$4,$7,$8,$9}'
done > "$R/ready.txt"
fill 270 0 10000 32 && fill 270 0 10000 0
fill 270 10000 5000 16 > "$R/pairA.log" 2>&1 &
a=$!
fill 270 15000 5000 16 > "$R/pairB.log" 2>&1 &
b=$!
wait "$a"
wait "$b"
fill 270 10000 10000 0
fill 270 20000 1000 32 && fill 270 20000 1000 0
fill 270 21000 1000 32 && fill 270 21000 1000 0
sleep 30
for g in 0 2; do
    for h in "$A" "$B" "$C"; do
        echo "$h"
        efs-mgmt kvdigest "$h" "$g"
    done
done > "$R/digest.txt"
```

Check the full digest rows for each group. Follow the shutdown and retention
instructions above. For each local capture directory include ready.txt
(or formed.txt for unchanged initial placement), digest.txt and the three
verified nN.bin files. From the evidence script directory run the following.

```sh
python3 -B -m unittest test_analyze test_follower
python3 -B follower.py "$SEPARATE_CAPTURE"
python3 -B follower.py "$GROUPED_CAPTURE"
```

The analyzer checks all recorded disk prefixes. For the timing join it
keeps data and progress through five seconds after the terminal digest
indices were applied locally. Reply transport through those indices is
joined across the idle tail, as described below. This excludes the
shutdown election in the split run from the measured log.
Frame analysis starts above the pre-load indices. This excludes attempts
to reach a member before its first start. Only file-bearing frames contribute
to the workload totals. Reject term changes during a workload, incomplete
logs, unmatched ranges or votes, and transport counts that do not reconcile.

- `frames.tsv` gives successful outbox sends and range classifications.
  E, W, Y and O are sender enqueue, send start, send return and transport
  completion. R, G and J are receipt, decode start and dispatch on the
  receiving machine. Never subtract timestamps from different machines.
  Compare data ranges in FIFO order. Replies are joined by group, endpoints,
  match and read context. U and T record the prior window and the newly
  queued range. Z captures the outstanding range on non-probe reply handling.
- `followers.tsv` gives microseconds per entry and peer. Filter `chosen=1`
  for the first peer. The `other_group` overlap intersects receipt to dispatch
  with the pump's receive persistence intervals for the other group.
  `leader_other` does this for reply receipt to match on the leader.
  `prior_sync` and `prior_window` are overlap measures within existing waits.
- `follower.json` gives distributions and repeat counts, including mean wait
  before dispatch of frames subsequently retried. The arm labels in these
  tables and the base analyzer's `workers` column denote one 32-thread
  client (solo), two 16-thread clients (pair) and one 32-thread client
  accessing one directory (oneA, oneB). One-arm-at-a-time verification
  requires exactly 22,000 CREATEs and 44,000 peer rows per cluster.

## Suffix comparison

[Result, safety checks and persistence alternatives](../../../docs/status/2026-12/d173-ack-suffix-20261230.md).
Use the three-member follower procedure above, fresh stores for every
measurement, buffered writes and normal durable syncs. Fixed voters 1, 2,
3 in both groups. No mount, data path or fragment quota. No other load
on the test cluster. Save stdout and stderr from each client together in
`solo.log`, `pairA.log`, `pairB.log`, `oneA.log` and `oneB.log`. Worker-zero
checks go to separate logs. Keep the monotonic `start` and `created` lines.
Do not include verification time in throughput. For each build run both
leadership layouts, completing any transfer before `ready.txt`. For split
use 1 for group 0 and 3 for group 2. For grouped use 1 for both.

### Source and builds

The original VM measurements used the build above. The product tree
under `src` and `include` was unchanged at `c935db2167a1`. The suffix VMs used
its archive with the exact `src/raft/raft.c` and `include/efs/raft.h` now in
`2c71d66d49a9`. The binaries include the base stamp and the observation
label. Before instrumentation the changed `raft.c` SHA-256 was
`7e318b1fed5c20b2a9b3b64714c6abb96c3b876f0813a42d6435aeddb7c9efba`.
To repeat from that commit on a reserved VM, use a fresh D and the same
clients and start procedure as above. Run from the source repository.

```sh
git archive 2c71d66d49a9 Makefile src include deps scripts |
    ssh "$H" "mkdir '$D' && cd '$D' && tar -xf -"
ssh "$H" "cd '$D' && python3 scripts/evidence/d173-batch/instrument.py --follower &&
    timeout 270 make -j2 EFS_GIT_ID=c935db2167a1 EFS_GIT_BRANCH=astra/meta-102 EFS_GIT_DESCRIBE=d173-suffix-observation EFS_BUILD_TIME=2026-12-30T15:48:00Z efsd"
```

The physical comparison used an exclusive performance hold on fcstor011,
RHEL 9.8, 24 CPUs and 250 GiB RAM. It ran in the order base grouped, base
split, changed grouped, changed split. One member per local NVMe slot
03, 07 and 09 respectively. Use the tracker's current IPv4 address on each
endpoint, ports 24361–24363 grouped and 24371–24373 split. Verify mounts,
free space, ownership and free ports before each start. Send each SHA once
with the site's serialized `send-src.sh`. Verify the archive tree against
the local commit. On the held server, set SHA to the 12-digit base or
changed ID, D to a new directory and REPO to the shared source mirror.

```sh
mkdir "$D" && cd "$D"
git -C "$REPO" archive "src/$SHA-tree" Makefile src include deps scripts | tar -xf -
python3 scripts/evidence/d173-batch/instrument.py --follower
timeout 520 make -j4 EXTRA_DEFS=-march=x86-64-v3 EFS_GIT_ID="$SHA" EFS_GIT_BRANCH=astra/meta-102 EFS_GIT_DESCRIBE=d173-observation EFS_BUILD_TIME="$(date -u +%FT%TZ)" efsd efs-mgmt efs-bench
```

Use these three tools together. Adapt the same start and fill commands
above with each member's own store and `D173_EVENTS="$R/n$N.bin"`.
Each fill has a 270 s limit. Confirm leaders and all six voter sets before
and after. Compare the full per-kind digests, check clean exits and verify
the captured event counts and hashes. The instrumented physical server
SHA-256 prefixes were `f539c2de4de2` and `9306fe73015e`.

### Tests and analysis

For the red test, in a scratch archive of `c935db2167a1` use only
`tests/test_raft.c` from `2c71d66d49a9`. Repeat with the complete changed
tree. Use Linux, a C compiler, Python 3 and dedicated test and temporary
directories on the reserved volume. Run the Python checks on the changed
tree only.

```sh
cc -std=c99 -D_GNU_SOURCE -Wall -Wextra -pthread -Iinclude -O1 -g tests/test_raft.c src/raft/raft_mem.c src/common/batch_obs.c src/common/telemetry.c src/common/log_ts.c src/raft/raft.c -o check-raft
timeout 90 ./check-raft
EFS_TEST_EARLY_READ_ACK=1 timeout 100 ./check-raft
make -j2 libefs.a
for t in raft_ack_window receive_persist recv_overlap readindex_completion k367_retract host_batch_handoff host_inbox raft_read_probe raft_pending_reads raft_read_admission host_durable_dispatch k584_raft_replay_durable raft_slow_sync raft_sync_rotation; do
    timeout 160 python3 "tests/test_$t.py" || exit 1
done
```

For the separate disk recovery check on the changed grouped VMs, restart
members 1, 2 and then 3 at their original addresses and stores using
`./efsd "$address" "$store" --metadata-only --discovery-port 0`.
Use new log, PID and trace names. Do not initialize, join or format again.
Check `raft-status` with 3 absent, then again after its return. Once both
groups are ready, `fill 270 0 22000 0` must give 22 distinct successful
directory checks. Repeat the 30 s idle and digest test, then stop normally.

Run from this script directory. Use a separate directory per capture.
Each VM capture uses a local copy of events.bin named n1.bin, n2.bin or
n3.bin. Use the same local clock for both client processes.

```sh
python3 -B -m unittest test_analyze test_follower
python3 -B follower.py "$CAPTURE"
python3 -B compare.py "$BASE_GROUPED" "$NEW_GROUPED" "$BASE_SPLIT" "$NEW_SPLIT"
```

The independent five-second cuts split one idle reply in the changed
grouped VM run. The full recording contained all 94 sends and receipts
for that key. For reply transport only, retain the full stream through
the digest index. Still require equal stage counts and a receipt before
the match advance. This never admits a later vote or data frame. Both
original VM frame, follower and JSON tables reproduced byte for byte.
A timeout on a trimmed suffix must match a prior partial success through
`lo - 1` after the preceding send, with the same original end. To count
these retries in each arm, scan `frames.tsv` in order by leader and send
time. Compare each timer frame's `lo` with the preceding data frame's
`lo` for the same group, leader and peer. Count increases and inspect
`ticks`. The changed grouped run had 11 in solo and 130 in pair, all 10.

### Retained evidence

- VM binary SHA-256 `19af08b4c56770b581e679b2224924a24b7b34afca01a5c0d520bb480b2e004d`.
  Under `/data1/efs/src/7bda96a88c-astra/` the new build is `suffix-20261230`
  and unit tree `raft-progress-units-20261230` on VM 1. Under
  `/data1/efs/runs/astra-meta-efs/` the new runs are `suffix-20261230`
  (including `replay.bin`) and `split-20261230`. VM 1 also has
  `raft-progress-units-20261230` logs. The two initial member 1 trace
  SHA-256 prefixes are `4297c5186b77` and `58160608a38f`.
- Physical names follow `astra102-d173-ARM-20261230` with ARM equal to
  `basegrouped`, `basesplit`, `newgrouped` or `newsplit`. Stores remain in
  `/data1/NN/NAME/nN`. The tracker run paths are `/tmp/efs/runs/NAME`,
  `/tmp/efs/logs/S/NAME`, `/tmp/efs/bin/S` and `~/efs/src/S`, where S is
  `c935db2167a1-d173obs` or `2c71d66d49a9-d173obs`. Build logs use ARM
  `base` or `new`. The shared evidence copies are in
  `~/orcd/scratch/efs/astra102-d173-20261230/ARM.tar.gz`. SHA-256 prefixes
  in the order above are `c360be4a839a`, `7b4290d4a400`, `9f2e5a86425c`,
  `54d6a0325bf3`. The physical reservation was released after shutdown.

### K136 on a retained three-voter test store

Run `scripts/evidence/d173-batch/live.py` from the benchmark binary directory.
Supply the three addresses in voter order with `--nodes`, the group 2 leader's
one-based number with `--target`, a fresh aligned file number with `--first`,
the resulting inode count with `--expected` and a fresh directory with
`--output`. Group 0 must be on voter 1. This **adds** 16,000 test files
and 16 directories. Let the members settle before starting.
It checks group 0 on voter 1 and group 2 on voter 3 during writes. After
readback, it compares all three replicas at equal positions per group.
Status probes cover both leaders and their followers throughout. Peer
freshness is in ticks. A probe is a sample, not a continuous recording.

### D173 mkdir under cleanup

On a private, metadata-only cluster with the retained six-operation build,
use a fresh alphanumeric prefix and a new timing file for each invocation.

```sh
EFS_TRANSPORT=tcp EFS_RPC_PROF=1 ./six "$seed" "$prefix" mkdir "$phases"
```

Discard pair 0 (128 operations). For pairs 1–5, compare 2,048 mkdir calls
after a three-second pause with 2,048 after a create, rename, unlink and
absence check on a second set of parents. Even rounds are the first arm.
Both arms use 32 threads, one parent each, and verify the inode and type of
every new directory. A pause does not prove cleanup has drained. Intersect
phase times with member logs. A `lane` line gives round, worker, finish
relative to phase start, summed operation time and longest operation, all
times in ns. Each run leaves 21,120 directories. Only files created and
verified by this trial are unlinked. Keep the ordinary five-round baseline
separate from profiles and these paired diagnostics.

For cleanup timing, run `python3 -B scripts/evidence/d173-batch/instrument.py --reap`
only in an unpacked archive before building the three observation servers.
Set `EFS_BATCH_OBS=1` and a fresh per-member `D173_EVENTS` file name.
This mode retains only Y records. Decode each as eight native 64-bit words
(kind, end µs, start µs, group, index, item count, apply result, term).
The interval runs from just before KV apply admission through the end of
the atomic apply scope. It excludes leader selection and replication.
Check all voter indexes and counts against one another after orderly stop.
