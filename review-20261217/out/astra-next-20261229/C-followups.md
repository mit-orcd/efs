# C · Futex waits and store checks

[Board #860](http://127.0.0.1:8765/ui/board/860) · K596 and K391 · EFS 1.0.1 · `156e831bb7bdf2d3337ff3c8cca1f2d0e9835943`

## C1 · Futex waits during a 1 GiB write

| Call size | Futex calls | Waits woken or timed out | Summed wait s, all threads | Longest wait ms | Write wall s |
|---|---:|---:|---:|---:|---:|
| 64 KiB | 357,052 | 117,690 | 917.363097 | 1573.341 | 11.604426303 |
| 1 MiB | 213,080 | 71,899 | 431.057235 | 1000.216 | 6.065686399 |

Each trial used a fresh mount. The writer created one file exclusively, wrote 1 GiB, called `fsync` and closed it. Wall time uses a monotonic clock. The mount trace used `strace -f -T -ttt -e trace=futex`. Futex counts cover entries from creation through close. Wait durations use `FUTEX_WAIT*` calls that returned 0 or ETIMEDOUT within that window. Each trace had completed waits on 100 different mount threads. Their durations overlap. A further 94 waits in each trace had no observed return, so their durations are **NOTRUN**. Exact counts of waits that slept and their off-CPU times are **NOTRUN** because strace measures elapsed syscall time and cannot show when the scheduler ran each thread.

- 64 KiB · 111,799 woke in 860.546642 s combined and 5,891 timed out in 56.816455 s combined. Other wait outcomes were 44,129 EAGAIN, 94 unfinished. Across all futex calls, 94 lacked a timed return.
- 1 MiB · 71,105 woke in 409.907865 s combined and 794 timed out in 21.14937 s combined. Other wait outcomes were 41,450 EAGAIN, 94 unfinished. Across all futex calls, 94 lacked a timed return.

### Most frequent mount syscalls in two separate 1 GiB writes

| Call size | Syscall | Calls per GiB | Seconds |
|---|---|---:|---:|
| 64 KiB | `futex` | 368,714 | 467.827360 |
| 64 KiB | `recvfrom` | 79,749 | 4.757771 |
| 64 KiB | `writev` | 50,720 | 2.904321 |
| 64 KiB | `poll` | 35,770 | 15.965475 |
| 64 KiB | `read` | 16,548 | 11.736066 |
| 64 KiB | `mprotect` | 1,661 | 0.039388 |
| 64 KiB | `setsockopt` | 1,622 | 0.119643 |
| 64 KiB | `sendmsg` | 513 | 0.026162 |
| 64 KiB | `fcntl` | 460 | 0.049235 |
| 64 KiB | `rt_sigprocmask` | 284 | 0.003817 |
| 1 MiB | `futex` | 234,360 | 328.599376 |
| 1 MiB | `recvfrom` | 65,508 | 9.517893 |
| 1 MiB | `poll` | 29,680 | 19.797717 |
| 1 MiB | `sendmsg` | 23,554 | 5.041994 |
| 1 MiB | `writev` | 6,757 | 0.846563 |
| 1 MiB | `read` | 2,212 | 9.103326 |
| 1 MiB | `setsockopt` | 1,890 | 0.397128 |
| 1 MiB | `fcntl` | 830 | 0.129922 |
| 1 MiB | `mmap` | 489 | 0.047581 |
| 1 MiB | `mprotect` | 393 | 0.035322 |

The second pair used `strace -c -f` on the mount and the same writer sequence. The table ranks by call count, breaking ties alphabetically. Seconds come directly from each summary and can overlap between threads.

## C2 · Store-directory checks after restart

| Store and name pattern | Errno or result | Count |
|---|---|---:|
| 01 · numeric fragment (N.N.N) | ENOENT | 2,048 |
| 04 · numeric fragment (N.N.N) | ENOENT | 2,048 |
| 05 · numeric fragment (N.N.N) | ENOENT | 2,048 |
| 06 · numeric fragment (N.N.N) | ENOENT | 2,048 |

**Yes.** For every one of the 2,048 fragment names, the same thread checked stores **01 → 04 → 05 → 06** in four consecutive calls. All 8,192 returned `ENOENT`.

Three members restarted with four stores each. Member 1 ran under `strace -f -y -ttt -s 1024 -e trace=access,faccessat,faccessat2`. The writer used 4,096 calls of 64 KiB, 256 MiB in total, then synced and closed the file. The reducer joins unfinished calls by thread and groups numeric fragment names by their relative location under each store. It counted 8,192 `access`, 0 `faccessat`, 0 `faccessat2` calls.

After the write, member 1 held 2,048 numeric fragment files. The stored names matched all 2,048 traced names exactly.

## Setup and retained evidence

Both phases used three private TCP members on fcstor012 and a single mounted client at a time on fstor007 under the normal login `erbmi1`. Each host verified `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/binaries.sha256` and used the existing binaries in its `156e831bb7bd/` directory. The client used private libfuse 3.18.3. The hosts were shared. All timings include tracer overhead.

- C1 used ports 24290–24292 and control port 24293, with a 16 GiB quota per member. The run roots are `fcstor012:/data1/08/astra-C1-20261229/` and `fstor007:/data1/efs/runs/astra-C1-20261229/`. The client holds `c1.json`, `c1.md`, the two `futex-*.strace` files and the two `counts-*.strace` summaries. Per-run JSON records identify the mount, writer interval, byte and call counts.
- C2 used ports 24340–24342 and control port 24343, with an 8 GiB quota per member. The four local roots are on fcstor012 under `/data1/01/astra-C2-20261229/`, `/data1/04/astra-C2-20261229/`, `/data1/05/astra-C2-20261229/` and `/data1/06/astra-C2-20261229/`. The 01 root contains member logs and `c2.strace`. `fstor007:/data1/efs/runs/astra-C2-20261229/` holds `c2-client.json` and the verified copy of the member trace and reductions in `member/`.
- Both phases retain `cluster.py`, `session.py`, `ctest.py`, `run.out`, `run.err`, `run.exit`, per-process logs and PIDs, attachment options and diagnostic output. See `next-20261229-paths.md` for each store and mount path.
