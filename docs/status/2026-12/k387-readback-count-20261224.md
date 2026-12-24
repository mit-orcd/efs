# K387's restart cell counted with a read-back (Dec 24, 2026)

**These figures are from a stamped COPY of the cell, not the gate's cell.** The copy stamps each round's bytes, reads
each file back through the next mount after `close()`, and writes its own records; that changes the load and the
timing. The diff is at the end. Nothing here is a gate result for the cell.

**Verdict: the client FAILS.** One of 24 capped runs ended with `efs-fuse` dead of SIGSEGV (K561). In the 43 complete runs no
read-back returned wrong bytes; some calls failed ([K510](../k/K510.md), [K559](../k/K559.md)).

| Series (member connection cap) | Complete runs | Writer calls | Read-backs | K510 `open()` | K559 `read()` | Other failed call | Wrong bytes | Crash |
|---|---|---|---|---|---|---|---|---|
| 128 (the cell's) | 23 | 788,313 | 157,662 | 3 (EIO 2, EBUSY 1) | 4 | 0 | 0 | 1 (r26, not counted) |
| 4,096 (default) | 20 | 1,369,845 | 273,969 | 0 | 0 | 0 | 0 | 0 |

Rates in the capped series: K510 3 in 23 runs, 3 in 788,313 writer calls. K559 4 in 23 runs, 4 in 157,662 read-backs.

## The calls that failed (capped)

Time is UTC: the call's start for `open()`, the mount's decode-error line for `read()`. A `read()` is of the named
writer's file through the next mount.

| Run | Kind | Call, errno | Mount, writer, round | Time | Seconds | Note |
|---|---|---|---|---|---|---|
| r10 | K510 | `open(O_CREAT\|O_TRUNC)`, EIO | 11, 2, after round 17 | 20:38:54.979 | 15.45 | `retry-stop type=47 attempts=0 reason=deadline`, then `reply-eio call=ll_setattr_run ms=8001`, at 20:39:10.430 |
| r19 | K510 | `open(O_CREAT\|O_TRUNC)`, EIO | 6, 0, after round 64 | 21:40:45.286 | 8.06 | `inode-rpc: retry-stop type=47 ... reason=deadline` |
| r25 | K510 | `open(O_CREAT\|O_TRUNC)`, EBUSY | 3, 2, after round 58 | 21:52:08.389 | 10.65 | `retry-stop type=63 ... reason=deadline` |
| r05 | K559 | `read()` on mount 8, EIO | 7, 2, round 49 | 20:29:59.572 | 10.91 | the retry 5 s later was right |
| r10 | K559 | `read()` on mount 11, EIO | 10, 2, round 10 | 20:39:16.477 | 19.70 | the retry was right |
| r13 | K559 | `read()` on mount 9, EIO | 8, 0, round 113 | 20:51:51.177 | 17.57 | the retry was right |
| r25 | K559 | `read()` on mount 3, EIO | 2, 3, round 50 | 21:52:18.706 | 10.51 | the retry was right |

None of the four `read()` errors has its own `read-fragments:` lines: r05, r10 and r13 ran before the variable was on,
and r25's mount had already printed its 64.

Each member's `errors=` on its `iostats: get` line is non-zero in every run, clean ones included, and counts every GET
reply that is not OK (NOT_FOUND too), so it does not show whether a store read failed.

No `fsync()`, `write()` or `close()` failed in a complete run. Mount logs of the capped series: `efs-fuse read:
decode error` 4 lines, `fetch published ... rc=-9` 5 lines, in 4 of 23 runs. Default cap: none of either in 20 runs.

**The two series differ in more than the cap's refusals.** Leadership changed 7 to 19 times in a capped run's restart
window and 0 or 1 times in a default run's (leadership hand-overs logged: 168 to 237, against 0). The series ran one
after the other, not interleaved.

## The crash (r26)

This is [K561](../k/K561.md). Mount 0's `efs-fuse`: `fatal SIGSEGV (11)`. No other log of any run has a fatal signal. Backtrace, resolved with
`addr2line` on the run's binary: `memset` <- `chunk_rec_entry` (`src/client/ops.c:335`) <- `apply_chunk_recs` (:363)
<- `pull_chunks_range` (:928) <- `efs_client_pull_chunks_range_absent` (:1240) <- `dcache_fetch_merge_base`
(`src/client/write.c:9447`) <- dirty flush <- append flush report <- `fsync`.

Cause, from the source (no red test): `efs_client_pull_chunks_range_absent` declares `struct pull_absent ab;` and sets
`bits`, `base` and `end` only. `refused`, `rbase`, `rend` and `hits`, added by K485 (`75c4894a12`), hold stack bytes. A
reply older than the row's `own_seq` is then written through that pointer. This can also overwrite memory without
crashing; the read-backs above do not rule that out for the other runs. The struct is still declared this way at
devel `1ac16d6dc2a6`.

**Calls failed because of the crash: 15 writer calls on mount 0** (`open()` ENOTCONN 7, `close()` ENOTCONN 3,
`fsync()` ECONNABORTED 2 and ENOTCONN 1, `write()` ECONNABORTED 1, `stat()` ENOTCONN 1). One more, an `open()` on
mount 11 with ENOTCONN after 13.81 s, ended while the harness was unmounting after the crash (inferred).

**Files mount 0 had `fsync()`ed successfully: all right.** 175 read-backs through mount 1 of its four writers' files
(44, 44, 43, 44) after a successful `fsync()`, all equal. All 175 were read before the crash; no `fsync()`ed data of
mount 0 was read after it. The one mount 0 file read after the crash was empty, as a successful `O_TRUNC` followed by a
failed `write()` leaves it.

The other 6 of r26's 2,075 read-backs: 3 of mount 11's files read through the dead mount 0 (ENOTCONN); 2 of mount 0's
files whose `fsync()` returned ECONNABORTED (ENOTCONN, during the harness's teardown, inferred); 1 empty file whose
`write()` had failed. The other 2,069 were equal.

## Per run

Every run started with no other `efsd` on the host (`pgrep -c -x efsd` = 0). Seconds are the whole cell. Leader
changes: `became leader` lines of the three members from 3 s before member 3's second start to 92 s after it. Every
capped run reached the cap on all 12 mounts, and no mount of a default run did. r04 and r15 are empty directories that stopped the loop, not runs.

### Cap 128

| Run | Writer calls | Failed | Read-backs | Equal | Load (1 min) | Seconds | Leader changes |
|---|---|---|---|---|---|---|---|
| r01 | 30600 | 0 | 6120 | 6120 | 11.15 | 114 | 15 |
| r02 | 34930 | 0 | 6986 | 6986 | 8.54 | 113 | 11 |
| r03 | 36560 | 0 | 7312 | 7312 | 8.88 | 115 | 11 |
| r05 | 35250 | 0 | 7050 | 7049 | 13.44 | 116 | 15 |
| r06 | 37215 | 0 | 7443 | 7443 | 10.33 | 113 | 19 |
| r07 | 35430 | 0 | 7086 | 7086 | 8.35 | 117 | 11 |
| r08 | 35355 | 0 | 7071 | 7071 | 8.06 | 114 | 15 |
| r09 | 36770 | 0 | 7354 | 7354 | 9.76 | 115 | 13 |
| r10 | 32131 | 1 | 6426 | 6425 | 9.25 | 113 | 15 |
| r11 | 39890 | 0 | 7978 | 7978 | 0.04 | 114 | 11 |
| r12 | 38005 | 0 | 7601 | 7601 | 10.31 | 116 | 7 |
| r13 | 31150 | 0 | 6230 | 6229 | 10.65 | 116 | 14 |
| r14 | 29315 | 0 | 5863 | 5863 | 9.45 | 119 | 16 |
| r16 | 33065 | 0 | 6613 | 6613 | 5.42 | 114 | 9 |
| r17 | 34490 | 0 | 6898 | 6898 | 8.12 | 114 | 13 |
| r18 | 34220 | 0 | 6844 | 6844 | 9.76 | 114 | 17 |
| r19 | 38451 | 1 | 7690 | 7690 | 8.60 | 117 | 13 |
| r20 | 31905 | 0 | 6381 | 6381 | 8.13 | 115 | 12 |
| r21 | 28980 | 0 | 5796 | 5796 | 8.42 | 117 | 14 |
| r22 | 32380 | 0 | 6476 | 6476 | 9.53 | 114 | 16 |
| r23 | 35815 | 0 | 7163 | 7163 | 9.09 | 115 | 10 |
| r24 | 35490 | 0 | 7098 | 7098 | 11.30 | 113 | 16 |
| r25 | 30916 | 1 | 6183 | 6182 | 9.95 | 114 | 19 |

r01 to r03 ran the first form of the copy (`3d2828a4d4`: the same read, coarser classes); the rest ran `d8c1d9d513`.
`EFS_READ_FRAG_PROF=1` from r16 on. The `read-fragments:` lines stop at 64 per mount (`src/client/read.c`, a literal).

### Cap 4,096

| Run | Writer calls | Failed | Read-backs | Equal | Load (1 min) | Seconds | Leader changes |
|---|---|---|---|---|---|---|---|
| d01 | 67230 | 0 | 13446 | 13446 | 2.77 | 113 | 0 |
| d02 | 75310 | 0 | 15062 | 15062 | 13.77 | 114 | 0 |
| d03 | 65970 | 0 | 13194 | 13194 | 12.95 | 112 | 0 |
| d04 | 65795 | 0 | 13159 | 13159 | 12.01 | 113 | 0 |
| d05 | 65345 | 0 | 13069 | 13069 | 12.53 | 115 | 1 |
| d06 | 71565 | 0 | 14313 | 14313 | 13.29 | 114 | 1 |
| d07 | 70730 | 0 | 14146 | 14146 | 12.70 | 114 | 1 |
| d08 | 65705 | 0 | 13141 | 13141 | 16.48 | 113 | 1 |
| d09 | 64715 | 0 | 12943 | 12943 | 11.70 | 113 | 0 |
| d10 | 70870 | 0 | 14174 | 14174 | 17.52 | 111 | 0 |
| d11 | 64975 | 0 | 12995 | 12995 | 16.17 | 113 | 0 |
| d12 | 72445 | 0 | 14489 | 14489 | 13.61 | 112 | 0 |
| d13 | 72630 | 0 | 14526 | 14526 | 11.43 | 112 | 0 |
| d14 | 65410 | 0 | 13082 | 13082 | 12.64 | 113 | 0 |
| d15 | 71970 | 0 | 14394 | 14394 | 13.67 | 112 | 1 |
| d16 | 64505 | 0 | 12901 | 12901 | 17.46 | 111 | 1 |
| d17 | 64525 | 0 | 12905 | 12905 | 15.16 | 113 | 1 |
| d18 | 72440 | 0 | 14488 | 14488 | 14.04 | 112 | 0 |
| d19 | 65655 | 0 | 13131 | 13131 | 15.63 | 112 | 0 |
| d20 | 72055 | 0 | 14411 | 14411 | 17.27 | 111 | 0 |

`read-fragments:` lines per run: 0 to 235. In d01, 185 of 186 were NOT_FOUND from all three members, none within 20 s
of the restart; the read-backs were all equal.

## Environment and reproduction

- Source `8162a574b7d3` (`src/` unchanged by the copy), on fcstor003 alone: 24 CPUs, kernel
  5.14.0-687.39.1.el9_8, libfuse 3.18.3, TCP, three members on the one host (2+1), 12 mounts of 4 writers, 1 MiB files,
  stores on `/data1/14` (1% used), buffered I/O.
- Binaries (sha256, first 16): cap 128 `efs-fuse` 63b61f6dba5ec8ff, `efsd` 74e176307d64d56c; cap 4,096 `efs-fuse`
  2b08ed322eda3180, `efsd` 301b3930a56169fd. `--version` of the cap 128 `efs-fuse` says `8162a574b7d3`; both trees were built with that build id.
- The copy is [`scripts/evidence/k387-readback/limit_restart_cell.py`](../../../scripts/evidence/k387-readback/limit_restart_cell.py)
  (as `d8c1d9d513`). `K387_READBACK_BREAK=1` is its proof arm: with it every read-back must say OTHER (it did: 4,777
  of 4,777).
- Beside it, each taking run directories as arguments: `scripts/evidence/k387-readback/check.py RUNDIR [nocap]` (the failed calls, their log lines
  and the stop rule), `scripts/evidence/k387-readback/totals.py RUNDIR...`, `scripts/evidence/k387-readback/geterr.py RUNDIR...` (each member's first and last get `errors=`),
  `scripts/evidence/k387-readback/leaders.py RUNDIR/rt...` (leader changes). `check.py` here is its last form; earlier runs' `check.txt` came from
  earlier forms. The series loop and the one-off tabulations name this host's paths and are not committed.
- Build: `make efsd efs-fuse efs-mgmt tests/faults/efsd`; for cap 128, first set `EFS_SERVER_MAX_CONNS` to 128 in
  `src/server/server_internal.h`, as K387's `gate.sh` does.
- One run, on a host with no other `efsd`, with `D` a new directory on the data volume and `M` a new mount root:

```bash
env EFS_STORE_ROOT=$D/stores TMPDIR=$D/stores EFS_MOUNT_ROOT=$M EFS_TRANSPORT=tcp EFS_READ_FRAG_PROF=1 K387_MOUNTS=12 python3 scripts/evidence/k387-readback/limit_restart_cell.py gate 1 $D/rt > $D/rt.log 2>&1
```

- A run takes about 115 s. The loop stopped on wrong bytes, or a read after an all-success round that failed on both
  tries; a failed call was recorded and the series went on. r26 stopped it.
- Kept on fcstor003: `/data1/14/k387count-bac30908/` (every run; r26 whole, its trace in
  `rt/c/k387cap-gate-1/w0-gate-1.log`) and `~/orcd/scratch/efs/8162a574b7d3-k387count-bac30908/` (the built tree and
  binary). No core file was found. Nothing was removed or copied elsewhere. The one-off scripts are in
  `~/orcd/scratch/efs/k387count-scripts-bac30908/`.

## The copy's diff against the cell

```diff
diff --git a/scripts/evidence/k387/limit_restart_cell.py b/scripts/evidence/k387-readback/limit_restart_cell.py
index e1fd70405f..013365a0da 100644
--- a/scripts/evidence/k387/limit_restart_cell.py
+++ b/scripts/evidence/k387-readback/limit_restart_cell.py
@@ -21,19 +21,74 @@ FORK = multiprocessing.get_context('fork')
 ops, lock, stop = [], threading.Lock(), FORK.Event()
 
 
-def expect(i, w):
-    return bytes([65 + (i * WRITERS + w) % 26]) * SIZE
+def expect(i, w, r):   # read-back: each round's bytes differ, so the previous round's content can be told from this one's
+    b = f'm{i:02}w{w}r{r:08}.'.encode()
+    return (b * (SIZE // len(b) + 1))[:SIZE]
 
 
-def writer(i, w, path):
+readbacks = []
+BREAK = os.environ.get('K387_READBACK_BREAK') == '1'   # proof arm: expectation off by one byte must read OTHER
+
+
+def read_class(name, i, w, r):
+    """the file read whole through another mount: EQUAL (round r), OLD (round r - 1), EMPTY, SHORT-NEW / SHORT-OLD
+    (a proper prefix of either), OTHER, or READERR with errno and seconds."""
+    t0 = time.monotonic()
+    try:
+        with open(name, 'rb', buffering=0) as f:
+            data = f.readall()
+    except OSError as e:
+        return {'class': 'READERR', 'errno': errno.errorcode.get(e.errno, str(e.errno)), 'secs': time.monotonic() - t0}
+    want = [bytearray(expect(i, w, r)), bytearray(expect(i, w, r - 1)) if r else bytearray()]
+    if BREAK:
+        for x in want:
+            if x:
+                x[5000] ^= 1
+    if data == want[0]:
+        return {'class': 'EQUAL'}
+    if r and data == want[1]:
+        return {'class': 'OLD'}
+    if not data:
+        return {'class': 'EMPTY'}
+    for x, name_ in zip(want, ('SHORT-NEW', 'SHORT-OLD')):
+        if len(data) < len(x) and data == x[:len(data)]:
+            return {'class': name_, 'size': len(data)}
+    bad = [k for k in range(min(len(data), SIZE)) if data[k] != want[0][k]]
+    first = bad[0] if bad else min(len(data), SIZE)
+    return {'class': 'OTHER', 'size': len(data), 'first_diff': first, 'differing_bytes': len(bad) + abs(SIZE - len(data)),
+            'head': data[first:first + 16].hex()}
+
+
+def readback(i, w, peer, r, rcs):
+    """one round's record. A read errno is retried once after 5 s; another result that is not EQUAL is read once more
+    after the writer's 0.2 s gap. The next round's record is the read after the next successful fsync."""
+    t0 = time.monotonic()
+    got = read_class(peer / f'm{i}w{w}.dat', i, w, r)
+    rec = {'mount': i, 'writer': w, 'round': r, 'read_mount': (i + 1) % MOUNTS, 'wall': time.time(), 'rcs': rcs, **got}
+    if got['class'] == 'READERR':
+        time.sleep(5)
+        rec['again'] = read_class(peer / f'm{i}w{w}.dat', i, w, r)
+    time.sleep(max(0, 0.2 - (time.monotonic() - t0)))
+    if got['class'] not in ('EQUAL', 'READERR'):
+        rec['again'] = read_class(peer / f'm{i}w{w}.dat', i, w, r)
+    with lock:
+        readbacks.append(rec)
+
+
+def writer(i, w, path, peer):
+    r = 0
     while True:
-        one(i, w, path)
+        rcs = one(i, w, path, r)
+        if rcs is None:
+            time.sleep(0.2)
+        else:
+            readback(i, w, peer, r, rcs)
+            r += 1
         if stop.is_set():
             return
-        time.sleep(0.2)
 
 
-def one(i, w, path):
+def one(i, w, path, r):
     fd = [None]
 
     def timed(op, fn):
@@ -52,23 +107,27 @@ def one(i, w, path):
     if timed('open', do_open) != 'OK':
         return
 
+    data = expect(i, w, r)
+
     def do_write():
-        if os.pwrite(fd[0], expect(i, w), 0) != SIZE:
+        if os.pwrite(fd[0], data, 0) != SIZE:
             raise OSError(errno.EIO, 'short write')
-    timed('write', do_write)
+    rcs = {'write': timed('write', do_write)}
     timed('stat', lambda: os.stat(path))
-    timed('fsync', lambda: os.fsync(fd[0]))
-    timed('close', lambda: os.close(fd[0]))
+    rcs['fsync'] = timed('fsync', lambda: os.fsync(fd[0]))
+    rcs['close'] = timed('close', lambda: os.close(fd[0]))
+    return rcs
 
 
-def writer_proc(i, path):
+def writer_proc(i, path, peer):
     # its own process: the parent must hold no fd on a mount, or every Popen of its (a new mount) waits in FUSE FLUSH
-    t = [threading.Thread(target=writer, args=(i, w, path / f'm{i}w{w}.dat')) for w in range(WRITERS)]
+    t = [threading.Thread(target=writer, args=(i, w, path / f'm{i}w{w}.dat', peer)) for w in range(WRITERS)]
     for x in t:
         x.start()
     for x in t:
         x.join()
     (OUT / f'ops-{i}.json').write_text(json.dumps(ops))
+    (OUT / f'rb-{i}.json').write_text(json.dumps(readbacks))
 
 
 def held(c):
@@ -116,7 +175,7 @@ def main():
         for i in range(MOUNTS):   # every mount before any load
             mounts.append(Mount(c, 1 + i % 3, f'w{i}-{ARM}-{ROUND}', env=env))
         for i, m in enumerate(mounts):
-            p = FORK.Process(target=writer_proc, args=(i, m.path), daemon=True)
+            p = FORK.Process(target=writer_proc, args=(i, m.path, mounts[(i + 1) % MOUNTS].path), daemon=True)   # read back on the next mount (another member)
             procs.append(p)
             p.start()
         time.sleep(15)
@@ -156,6 +215,9 @@ def main():
               'seconds_of_90_without_a_connection_to_it_per_mount': none_s,
               'seconds_from_member_back_to_first_connection_per_mount': [next((t for t, v in samples if v[i] > 0), None) for i in range(MOUNTS)],
               'writer_calls': len(done), 'writer_failed_calls': sum(o['rc'] != 'OK' for o in done)}), flush=True)
+        rb = [x for f in OUT.glob('rb-*.json') for x in json.loads(f.read_text())]
+        print('RB TOTALS', json.dumps({'files_compared': len(rb), **{k: sum(x['class'] == k for x in rb) for k in ('EQUAL', 'OLD', 'EMPTY', 'SHORT-NEW', 'SHORT-OLD', 'OTHER', 'READERR')},
+              'not_equal_after_all_calls_ok': sum(x['class'] != 'EQUAL' and set(x['rcs'].values()) == {'OK'} for x in rb)}), flush=True)
     finally:
         stop.set()
         for m in mounts:
```
