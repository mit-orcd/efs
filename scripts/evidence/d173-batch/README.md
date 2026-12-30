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
