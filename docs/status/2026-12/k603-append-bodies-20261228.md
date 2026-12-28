# K603: what a small O_APPEND write() prepares (Dec 28, 2026)

Source: trial `83e7c58bc2`, `efs_client_append_stage_alloc/_enter/_commit` in `src/client/write.c`.

## By source

- **Why bodies before the reservation:** once the member has granted the place, the write cannot fail. So the body,
  cache entry, own-byte record and unit row for the worst alignment (`ceil(size/cs)+1` chunks) are taken first. This
  is unchanged.
- **Why cleared:** a pool buffer holds old bytes. The append owns only `[off, off+n)` of a chunk; the rest of the body
  is stored or shown only after a merge with the published chunk, and was zero before this change.
- **What was wasted:** both bodies were cleared whole before the place was known, also the second one (unused by a
  write that does not cross a boundary) and the range the write then copies over.
- **The 64 shards** (`_stage_enter`): each shard's mutex is taken and its `pressure_slots` entries are searched for
  this file, to refuse (before the RPC) a typed owner, taken-back bytes, a partial-length body or an unreported
  `write()` past the end. Unchanged, not measured.

## Repair

`_alloc` no longer clears the bodies. `_commit` touches the stage's body only when the cache entry has none: it clears
`[0, off)` and `[off+n, cs)`, copies the append's bytes in, and only then installs it with `dcache_take`, so a body is
never visible with old bytes in it. What the cache then holds is byte for byte what it held before this change. An entry
that has a body gets the `memcpy` under the slot mutex as before; the staged one goes back to the pool untouched.

The clear runs under the slot's shard mutex (one of 64, 1,024 slots each), where the `memcpy` already ran: clearing
126,976 bytes takes 3.2 us on fstor007 (memset, 64 MiB walked 20 times), once per installed body. Not clearing at all
would need a proof about every reader of a body without a base.

## Counts (`tests/test_append_prepared.py`, cs = 128 KiB, pool buffers filled with 0xA5 first)

| bytes cleared per append | before | after |
|---|---|---|
| the chunk already has a body | 262,144 | 0 |
| a body installed: 4 KiB at a chunk's start, middle, end, past a grow, after a failed append | 262,144 | 126,976 |
| 4 KiB across a boundary, both installed | 262,144 | 258,048 |
| 1 MiB, aligned / at offset 100 | 1,179,648 | 0 / 131,072 |

In a run of 4 KiB appends most find a body: a diagnostic build counted 1,984 of 2,048 (64 installed, one per chunk,
8 MiB appended to one file). That is about 4 KiB cleared per append instead of 256 KiB. An earlier version of this
page said the opposite, read from source; it was wrong.

The unit requires every byte of an installed body to be the append's or zero, at the moment of `dcache_take` and
afterwards (`efs_dcache_overlay` shows the base everywhere else), a held body to change only where the append writes,
and covers refused, short and retried placements. It goes red with either clear removed, with a clear or the copy moved
after the install, and with a byte of a held body changed outside the append. `test-slow` now runs `--mutations`
(12.7 s; three of its five strings had gone stale unnoticed).

## Mounted and sanitizers (fstor007, host shared, `02cd88bf32` on `claude/102-decided` `f6cfa91a19`)

`scripts/evidence/k603/append_cells.py check`: two mounts, two threads each, 300 records of 4 KiB per thread with
O_APPEND, every record exactly once through a third mount; an append after an ftruncate that grew the file reads zeros
in the gap (three sizes). PASS over TCP and RDMA, as `test_k272_append_second_fd` does; for both, every member and mount
log says `transport tcp` or `transport rdma: rdma on mlx5_0`.

Over TCP only: `test_k137_shared_append`, `test_k188_held_append`, `test_k211_append_beside` PASS. Their scripts force
TCP, so they are NOTRUN over RDMA. `test_k188_held_append lost` failed when the caller asked for RDMA because its
read helper did not get the test's environment; with `env=env` it passes (in this branch).

The unit (also `--sanitize`, `--mutations`), every slicer of the stage, and `test_make_test_recipe.py` PASS. Sanitizer
entries whose test reads `write.c`: TSan 53 run, 0 failed; ASan 54 run, 0 failed (`k510_truncate_caller` among them).
The unit also passed under valgrind 3.28.0 with each pool body marked undefined (old base).

The whole lists of `client/write` and `client/efs_fuse.write` were run on the old base `83e7c58bc2` (source
`1e6effc1c7`): 200 of 202 PASS, `test_k252_mounted` and `test_k249_close_slot_put` PASS on a fault build. Not rerun on
the new base.

## Speed: less client CPU, an append is no faster (PASS on the bars, fcstor006, Dec 28)

Verdict: the repair lowers efs-fuse CPU in all three append cells; 4,096 appends take about 59 s in both arms (14.4 ms
each). That waiting is not K603's (row K627). Base `f6cfa91a19`, head `342517b695`; native `make all` with gcc 11.5.0
(efs-fuse sha256 head `409bca069aae...`, base `5d1b2154ea6e...`; both arms ran the head's efsd, the server source is
the same). fcstor006 held alone, three loopback members and one mount, TCP, stores on `/data1/02` (nvme6n1, 0 MB
written in 30 idle seconds, 4.8 GB in every run), cluster 60 s old at the first measured write, six pairs, order
alternating.

| cell (ratio per round, then the median) | base | head | median ratio | bar | |
|---|---|---|---|---|---|
| append, one file: CPU s/GiB, head/base | 19.2 to 22.4 | 18.6 to 19.2 | 0.88 (5 of 6 rounds below 1, one equal) | below 1.00 in 5 of 6 | PASS |
| 31 appends per file: CPU s/GiB, head/base | 15.4 to 17.3 | 11.5 to 13.5 | 0.79 (6 of 6 below 1) | at most 1.03 | PASS |
| 16 files at once: CPU s/GiB, head/base | 31.4 to 32.6 | 25.6 to 26.2 | 0.82 (6 of 6 below 1) | at most 1.03 | PASS |
| append, one file: wall s, head/base | 59.0 to 59.1 | 58.8 to 59.2 | 1.00 | at most 1.03 | PASS |
| 16 files at once: wall s, head/base | 6.0 to 6.1 | 5.9 to 6.1 | 1.00 | at most 1.03 | PASS |
| plain 1 MiB write(): MiB/s, head/base | 444 to 471 | 438 to 472 | 1.00 | at least 0.97 | PASS |

Per round, head/base (append CPU; 31-per-file CPU; 16-files CPU; MiB/s): 1: 0.85, 0.78, 0.82, 0.99. 2: 0.94, 0.88,
0.82, 0.98. 3: 0.85, 0.83, 0.82, 1.06. 4: 0.91, 0.78, 0.80, 1.00. 5: 1.00, 0.72, 0.82, 1.00. 6: 0.83, 0.81, 0.83, 1.00.

In CPU per append, the one-file cell is about 83 us on the base and 71 us on the head (medians). The clock ticks every
10 ms and a run's append cell is about 30 ticks, so one round resolves about 3%.

Set after the plan above: 4,096 appends per cell instead of 16,384, chosen before any measured round, to fit the time
on the host (14 ms per append). The pairs counted here have both metadata groups moved to member 1 before the 60 s
wait; leaders were `{0: 1, 2: 1}` at start and end of all twelve runs. That rule was set after three runs of a first
series had been seen.

### First series: placement left to the election

Only round 5 had the same leaders in both arms; the other five are not comparable, leaders differ. Where group 2 was
led by another member than group 0, writes were slower (plain 404 to 415 MiB/s, 63.5 s for the appends). The code cannot
cause it: both arms run one efsd binary and the leaders are printed before any client mounts.

| round | arm: leaders {group: member}; append CPU s/GiB, append s, 31-per-file CPU, 16-files CPU, 16-files s, MiB/s |
|---|---|
| 1 | base {0:1,2:1}: 21.8, 58.9, 16.7, 31.4, 6.0, 472. head {0:1,2:3}: 20.5, 63.5, 14.7, 25.6, 6.5, 405 |
| 2 | base {0:3,2:2}: 20.5, 67.8, 20.5, 39.0, 8.7, 414. head {0:1,2:3}: 20.5, 63.5, 14.1, 26.2, 6.4, 404 |
| 3 | base {0:1,2:1}: 21.8, 59.0, 14.1, 30.7, 6.0, 447. head {0:1,2:2}: 21.1, 63.6, 14.1, 27.5, 6.5, 415 |
| 4 | base {0:1,2:2}: 23.7, 63.8, 17.3, 30.7, 6.5, 407. head {0:1,2:3}: 20.5, 63.7, 14.7, 26.2, 6.4, 406 |
| 5 (counts) | base {0:1,2:2}: 23.7, 63.4, 17.9, 32.0, 6.5, 410. head {0:1,2:2}: 19.8, 63.5, 14.7, 25.6, 6.5, 408 |
| 6 | base {0:1,2:1}: 21.8, 59.0, 15.4, 32.0, 6.0, 459. head {0:1,2:2}: 19.2, 63.5, 15.4, 25.6, 6.5, 411 |

### What is left of the head's append CPU (hint for K627)

One `perf record -F 4999` of efs-fuse, 40 s inside the one-file append cell, outside the series: kernel 61%, efs-fuse
21%, libc 13%, vdso 3%, libfuse 1%. Largest symbols: `retbleed_return_thunk` 3.8%,
`efs_client_append_stage_enter` 3.5% (the walk of the 64 shards), `blake3_hash_many_avx2` 2.8%, `pthread_mutex_lock`
2.6%, `memset` 2.4%. This is CPU only; where the 14 ms of waiting go was not measured.

### Reproduce

`bash pairs.sh build`, then `bash pairs.sh run`, on a host held alone, with the two source trees unpacked under the
paths it names and `wrap.py` saved as `~/efs/k603-wrap2.py`. Both ran outside the repository; nothing on the host was
removed (kept: `/data1/02/k603-c60d`, `~/orcd/scratch/efs/src/k603-speed-{head,base}-c60d`, `/tmp/efs/mounts/k603-c60d`).
The profile is the same wrapper plus `perf record -F 4999 -p <efs-fuse pid> -- sleep 40`, 8 s after the cluster-age line.

`wrap.py`:

```python
# K603 speed wrapper: cluster 60 s old before the first measured write (age printed), metadata leaders printed.
import os, runpy, sys, time
sys.path.insert(0, 'tests')
import k33_daemons as k
born = []
start, members, stop = k.Cluster.start, k.Cluster.wait_members, k.Cluster.stop_all
def start_(self, *a, **kw):
    born or born.append(time.time())
    return start(self, *a, **kw)
def members_(self, *a, **kw):
    r = members(self, *a, **kw)
    k.place_leaders(self, 1)
    time.sleep(max(0, 60 - (time.time() - born[0])))
    print(f'cluster age {time.time() - born[0]:.0f} s, leaders {self.leader_placement(1)}', flush=True)
    return r
def stop_(self):
    print(f'leaders at end {self.leader_placement(1)}', flush=True)
    return stop(self)
k.Cluster.start, k.Cluster.wait_members, k.Cluster.stop_all = start_, members_, stop_
sys.argv = ['append_cells.py'] + sys.argv[1:]
runpy.run_path('scripts/evidence/k603/append_cells.py', run_name='__main__')
```

`pairs.sh`:

```bash
#!/bin/bash
# K603 speed pairs on fcstor006, held alone. usage: pairs.sh trial|build|run. Deletes nothing.
R=/data1/02/k603-c60d; L=$R/log-placed
H=$HOME/orcd/scratch/efs/src/k603-speed-head-c60d; B=$HOME/orcd/scratch/efs/src/k603-speed-base-c60d
mkdir -p $L $R/tmp /tmp/efs/mounts/k603-c60d
export EFS_STORE_ROOT=$R TMPDIR=$R/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts/k603-c60d EFS_TRANSPORT=tcp
if [ "$1" = build ]; then
  for p in "$H 342517b695f7" "$B f6cfa91a1930"; do set -- $p; mkdir -p $1
    [ -e $1/Makefile ] || git -C $HOME/orcd/scratch/efs/efs-src.git archive src/$2-tree | tar -x -C $1 || exit 1
    (cd $1 && timeout 1200 make -j24 all > $L/build-$2.log 2>&1) || { echo BUILD FAIL $2; exit 1; }
  done
  sha256sum $H/efs-fuse $B/efs-fuse $H/efsd | cut -c1-80; gcc --version | head -1; echo BUILD OK; exit
fi
cd $H || exit 1
one() { # $1 round $2 arm $3 count
  local fuse=$H/efs-fuse; [ $2 = base ] && fuse=$B/efs-fuse
  K603_FUSE=$fuse timeout 900 python3 $HOME/efs/k603-wrap2.py speed $3 > $L/$1-$2.log 2>&1
  echo "round $1 $2 rc=$? :: $(grep -E '^cluster age|^speed:|^leaders at end' $L/$1-$2.log | tr '\n' ' ')"
  [ -s $L/$1-$2.log ] && grep -m3 -E 'Error|assert' $L/$1-$2.log | cut -c1-200
}
if [ "$1" = trial ]; then one trial head ${2:-512}; echo TRIAL DONE; exit; fi
written() { awk '$3=="nvme6n1"{printf "%.0f", $10*512/1e6}' /proc/diskstats; }
a=$(written); sleep 30; echo "drive nvme6n1 idle 30 s: $(( $(written) - a )) MB written; $(uptime)"
for r in 1 2 3 4 5 6; do
  if [ $((r % 2)) = 1 ]; then order="base head"; else order="head base"; fi
  for arm in $order; do w=$(written); one $r $arm 4096; echo "  drive wrote $(( $(written) - w )) MB; load $(cut -d' ' -f1-3 /proc/loadavg)"; done
done
echo PAIRS DONE
```
