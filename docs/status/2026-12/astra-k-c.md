# Astra Group C — retained metadata and mount RSS

Board [791](http://127.0.0.1:8765/ui/board/791), measured on 2026-12-23 UTC.
Stock source `f3ef950d96c3d615e9942f61d5509883f5839c8d` on the existing
plain-build E0 fixture. The archived executables report no embedded Git metadata.
Their SHA-256 digests are listed below. Both tracker host grants were shared.
Timings are indicative on these shared hosts.

- **Client** — fstor007, RHEL 9.7, EPYC 9274F, stock `efs-fuse`, private
  `/data1/efs/libfuse/3.18.3/lib/libfuse3.so.4`. Buffered POSIX I/O with default
  mount options. Local comparison is XFS on `/data1` on the same host.
- **Servers** — fcstor012, RHEL 9.8, EPYC 7402P, existing healthy E0 via
  TCP `10.1.223.66:23840,23841,23842`. Three members, one store each, 2+1 data
  protection and a 32 GiB quota per member. Initial quota availability was
  32,521,388,032 bytes per member.
- **Executable SHA-256** — client
  `452ae8df4890c26ff0051bf96df884805e64d9839c862c7d0b042907fca3ac22`,
  server `f11b8a08ac899a3b7f4ad18afa19f1b5716764aa6f003c59cf91710c8072a764`.

## Paired results

| Row | Check | EFS result | Local result | Same or different |
| --- | --- | --- | --- | --- |
| K454 | Make and remove 1,000 directories per round | PASS. All calls returned 0, errno 0. See per-member metadata deltas below. | 1,000 successful mkdir calls per round. Rmdir and retained-growth comparison not applicable. | Same mkdir return. Removal comparison not applicable. |
| K492 | Create and unlink 100,000 empty files per round | PASS. All creates, closes and unlinks succeeded. See bytes per file below. | not applicable | not applicable |
| K499 | Compare empty-file retained growth with 180 B/file | Across all three members the apparent B/file values were 5,178.68019, 5,461.68879 and 5,440.51079. Allocated B/file values were 5,413.43744, 5,378.00704 and 5,358.30528. | not applicable | Every member exceeded 180 allocated B/file in every round. |
| K198 | 30-minute write/fsync/rename/read/unlink loop and minute RSS | NOTRUN. The ORCD monitoring connection failed during K492/K499 round 3 and Group C stopped launching workloads. | not applicable | not applicable |
| K356 | 10 GiB removal and fragment reclamation delay | NOTRUN. E0 has one store per member. | not applicable | not applicable |

The local side retains the 3,000 directories created during K454.
Every round used a fresh subdirectory, and the open result was a nonnegative
file descriptor recorded in the raw result. Successful Python wrappers for
otherwise void operations are recorded as POSIX return 0 with errno 0.
Fable #5510 discontinued local comparisons after K454 and required stopping
Group C if any member exceeded 80% of its store quota. Only failed calls
have a meaningful kernel errno. The probe reports read and
write lengths in bytes, and verifies the complete read payload.

## Post-removal metadata

Used GNU `du -s -B1` for allocated bytes and `du -s -B1 --apparent-size`
for apparent bytes, immediately before each round and after its completion.
The table sums `meta` and `mdraft` deltas per member, in store order
`02 / 03 / 07`. Store samples keep both paths individually.
These are net directory-size observations after removal on a shared cluster.
Allocation granularity, log rotation, compaction, concurrent work, and sampling
time can change the result. The samples capture post-round directory size at those times.

| Round | EFS elapsed s | Local elapsed s | EFS allocated Δ B (02 / 03 / 07) | EFS apparent Δ B (02 / 03 / 07) | Allocated B/item (02 / 03 / 07) | Apparent B/item (02 / 03 / 07) |
| --- | ---: | ---: | --- | --- | --- | --- |
| dirs 1 | 1.923 | 0.018 | 16,384 / 32,768 / 32,768 | 5,272 / 9,920 / 9,920 | 16.384 / 32.768 / 32.768 | 5.272 / 9.92 / 9.92 |
| dirs 2 | 1.768 | 0.018 | 0 / 0 / 0 | 0 / 0 / 0 | 0.0 / 0.0 / 0.0 | 0.0 / 0.0 / 0.0 |
| dirs 3 | 1.842 | 0.022 | 0 / 0 / 0 | 0 / 0 / 0 | 0.0 / 0.0 / 0.0 | 0.0 / 0.0 / 0.0 |
| empty 1 | 401.328 | not applicable | 180,445,184 / 180,441,088 / 180,457,472 | 172,621,473 / 172,619,431 / 172,627,115 | 1,804.45184 / 1,804.41088 / 1,804.57472 | 1,726.21473 / 1,726.19431 / 1,726.27115 |
| empty 2 | 403.565 | not applicable | 179,273,728 / 179,273,728 / 179,253,248 | 182,061,525 / 182,050,121 / 182,057,233 | 1,792.73728 / 1,792.73728 / 1,792.53248 | 1,820.61525 / 1,820.50121 / 1,820.57233 |
| empty 3 | 399.722 | not applicable | 178,610,176 / 178,606,080 / 178,614,272 | 181,337,575 / 181,357,444 / 181,356,060 | 1,786.10176 / 1,786.0608 / 1,786.14272 | 1,813.37575 / 1,813.57444 / 1,813.5606 |

**Measurement note (Fable #5586)**

1. Each empty-file round created 100,000 files and unlinked each file before creating the next.
2. Each member's allocated-byte delta sums the recursive `du -s -B1` deltas for its store's `meta/` and `mdraft/` directories. The sibling `log/` and `data/` directories are outside that sum. Any WAL files inside the measured directories contribute to the total. A separate WAL inventory or byte count was not recorded.
3. Compaction, member restart, and the exact time from the final create to the `du` reading were not recorded. The post-round sample commands began roughly 5, 5 and 14 seconds after the probes finished, respectively.
4. The empty-file rows already show the post-unlink reading minus the pre-round baseline. A create-only reading was not recorded.

## Quota monitoring interruption

At 22:12 UTC the shared ORCD socket disappeared. The last sampled quota was
5.350% on each member at 22:12:18 UTC. The monitor lost access to fstor007
before it could stop the screened empty-file probe. After the socket
returned, its log and 22:13:06 UTC completion marker confirmed all 100,000
creates, closes and unlinks in round 3. The recovered post-round snapshot
again showed 5.350% on each member, but the intervening quota was unobserved.
Round 3 completed 48 seconds after the last quota sample. Group C stopped launching
work after the interruption, so the planned three K198 rounds are NOTRUN.

## Capacity and retained evidence

The up-front metadata planning envelope was 303,000 items × 65,536 bytes =
19,857,408,000 bytes per member. The unstarted memory rounds were budgeted
separately at up to 5,400 cycles × 1 MiB = 5,662,310,400 bytes per member,
including data and metadata. These were planning assumptions checked against
observed usage. Minimum reported per-member availability across the round
boundaries was 32,521,388,032 bytes. The metadata-round pre/post captures also record
allocated bytes for each complete member store and the cluster health summary.
The five-second quota polling loop plus command time collected
109 samples across the three members after Fable #5510.
Peak per-member quota utilization was 5.350%.

- fstor007 local fixtures and run temporary directory —
  `/data1/efs/runs/astra-k-c-791/local` and `/data1/efs/runs/astra-k-c-791/tmp`.
- fstor007 mountpoint — `/data1/efs/mounts/astra-k-c-791`, gracefully unmounted. Its lock file
  is `/data1/efs/mounts/.efs-astra-k-c-791.lock`.
  E0 retains the empty round fixture directories under `/kc791/`.
- fcstor012 E0 stores — `/data1/02/astra-e`, `/data1/03/astra-e`,
  `/data1/07/astra-e`.
- Shared ORCD scratch — `/home/erbmi1/orcd/scratch/efs/astra-k-c-791/`.
  Files include `probe.py`, `probe-before-5510.py`, `quota-monitor.log`, `{dirs,empty}-r{1,2,3}.{efs,local}`,
  `{dirs,empty}-r{1,2,3}-{before,after}.store`, local size samples,
  completion timestamps, the staged but unexecuted `memory.py`,
  `client-start.log`, `client-stop.log`, and
  `efs-fuse.log`. `SHA256SUMS` manifest SHA-256: `b961fbbc9048f0bddd1169b4e6a631a7aa92df5177a7ab11f1f8204d1c91efe1`.

## Reproduction

Use the three healthy E0 members and a fresh namespace. Run the client in a
screen with this environment and command. Set the same `TMPDIR` for stop.

```sh
build=$HOME/efs/src/f3ef950d96c3-astra
run=/data1/efs/runs/astra-k-c-791
mnt=/data1/efs/mounts/astra-k-c-791
logs=$HOME/orcd/scratch/efs/astra-k-c-791
export TMPDIR="$run/tmp" EFS_TRANSPORT=tcp EFS_FUSE_LOG="$logs/efs-fuse.log"
cd "$build"
scripts/client.sh 10.1.223.66:23840 "$mnt" -f
```

In a separate shell create the fresh `"$mnt/kc791"` parent. On fcstor012,
record the health and capacity before and after each round using the commands
below. Start each of the three rounds for each mode in a screen with the
same `TMPDIR` assignment. Wait for the round and review the store
samples before advancing. The driver takes the mount PID from its exact
command line.

```sh
# fcstor012, before and after each round
date -u +%FT%TZ
"$HOME/efs/src/f3ef950d96c3-astra/efs-mgmt" status 10.1.223.66:23840
du -s -B1 /data1/{02,03,07}/astra-e/{meta,mdraft}
du -s -B1 --apparent-size /data1/{02,03,07}/astra-e/{meta,mdraft}
du -s -B1 /data1/{02,03,07}/astra-e

# fstor007, mode=dirs or empty and round=1, 2, or 3
pid=$(pgrep -f "^./efs-fuse 10.1.223.66:23840 $mnt -f$")
python3 "$logs/probe.py" "$mode" "$mnt/kc791" efs "$round" "$pid"
# Only the historical K454 local counterpart ran.
python3 "$logs/probe-before-5510.py" dirs "$run/local" local "$round" "$pid"
du -s -B1 "$run/local"

# fstor007, after all rounds
cd "$build"
scripts/client.sh stop "$mnt"
```

The pre-Fable #5510 probe source follows. Later rounds used this source
with a local-side early exit and the driver omitted local workloads. The EFS side requires authorization to remove
only its test-created entries. Each successful call result is recorded as
a histogram by operation and return value. Unexpected errors terminate
the probe and record the return and errno.

```python
import collections
import datetime
import os
import sys
import time

mode, root, side, round_no, *args = sys.argv[1:]
successful = collections.Counter()
started = time.monotonic()

def call(name, fn, *arguments):
    try:
        value = fn(*arguments)
    except OSError as exc:
        print(f"{name} return=-1 errno={exc.errno} operation={sum(successful.values()) + 1}", flush=True)
        raise
    successful[name, 0 if value is None else value] += 1
    return value

def sample(pid, minute):
    with open(f"/proc/{pid}/status") as status:
        rss = next(line.split()[1] for line in status if line.startswith("VmRSS:"))
    print(f"rss minute={minute} elapsed_s={time.monotonic()-started:.3f} KiB={rss}", flush=True)

target = f"{root}/{mode}-r{round_no}"
print(f"start={datetime.datetime.now(datetime.timezone.utc).isoformat()} {sys.argv!r}", flush=True)
if mode == "memory" and side == "local":
    print("NOTRUN: local unlink is outside removal authorization; no efs-fuse on local XFS", flush=True)
    sys.exit(0)
call("mkdir_fixture", os.mkdir, target, 0o700)
try:
    if mode in ("dirs", "empty"):
        count = {"dirs": 1000, "empty": 100000}[mode]
        for i in range(count):
            path = f"{target}/{i:06d}"
            if mode == "dirs":
                call("mkdir", os.mkdir, path, 0o700)
                if side == "efs":
                    call("rmdir", os.rmdir, path)
            else:
                fd = call("open_create", os.open, path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                call("close_create", os.close, fd)
                if side == "efs":
                    call("unlink", os.unlink, path)
        if side == "local":
            print("NOTRUN: local removal and post-removal measurement", flush=True)
    else:
        pid = int(args[0])
        payload = b"k" * 4096
        started = time.monotonic()
        next_minute = 1
        sample(pid, 0)
        for i in range(1800):
            if time.monotonic() >= started + 1800:
                break
            start_at = started + i
            time.sleep(max(0, start_at - time.monotonic()))
            now = time.monotonic()
            if now >= started + 1800:
                break
            if now >= started + 60 * next_minute:
                sample(pid, next_minute)
                next_minute += 1
            src = f"{target}/{i:06d}.src"
            dst = f"{target}/{i:06d}.dst"
            fd = call("open_create", os.open, src, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            if call("write", os.write, fd, payload) != len(payload):
                raise RuntimeError("short write")
            call("fsync", os.fsync, fd)
            call("close_create", os.close, fd)
            call("rename", os.rename, src, dst)
            fd = call("open_read", os.open, dst, os.O_RDONLY)
            if call("read", os.read, fd, len(payload)) != payload:
                raise RuntimeError("read mismatch")
            call("close_read", os.close, fd)
            call("unlink", os.unlink, dst)
        time.sleep(max(0, started + 1800 - time.monotonic()))
        sample(pid, 30)
        if next_minute != 30:
            raise RuntimeError("missed one or more RSS sampling intervals")
finally:
    for (name, value), count in successful.items():
        if isinstance(value, bytes):
            value = len(value)
        print(f"{name} return={value} errno=0 count={count}", flush=True)
    print(f"elapsed_s={time.monotonic()-started:.3f}", flush=True)
```
