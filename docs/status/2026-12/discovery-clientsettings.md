# Settings the EFS client reads

Source pin: `7c4f50cab06a43e30888eedeaf47200aed014581`. The table covers
`getenv()` call sites in `src/client/` (including indirect names and the
benchmark's shared perf-path setting) and mount arguments EFS checks, inserts,
or consumes there. EFS forwards the remaining FUSE options to libfuse
(`efs_fuse/main.c:1165–1179,1264,1415`). For those options, EFS delegates the
syntax, defaults and bounds to libfuse. `--help-fuse` prints the linked
library's option reference (`efs_fuse/main.c:1035–1037`).

Source locations below are relative to `src/client/` unless they start with `include/`. All numeric ranges
are inclusive. For path values, “OS limits” means EFS adds no length check
and the called filesystem operation determines whether the path works.
“Presence” means unset is off and every present string, including empty or
`0`, is on. “Text switch” means unset, empty and exactly `0` are off and
all other strings are on. “First use” indicates a cached initialization
at the named site. Rows marked “fault build” require `EFS_FAULTS`.

| Name | Type and default | Accepted values and handling | When read | Source |
| --- | --- | --- | --- | --- |
| `--bench` | Removed CLI options, absent | Each exact token is refused with exit 2. | Startup scan | `efs_fuse/main.c:1042–1050` |
| `--bench-mib` | Removed CLI options, absent | Each exact token is refused with exit 2. | Startup scan | `efs_fuse/main.c:1042–1050` |
| `--bench-time` | Removed CLI options, absent | Each exact token is refused with exit 2. | Startup scan | `efs_fuse/main.c:1042–1050` |
| `clone_fd` | FUSE loop switch, libfuse default | Off/on as parsed by libfuse, passed through unchanged. EFS adds no range check. | Once at mount startup | `efs_fuse/main.c:615,1264,1438` |
| `EFS_BUF_BUDGET_TRACE` | Text switch, off | Off/on per text-switch rule | Once at buffer-pool initialization | `bufpool.c:435–439` |
| `EFS_DCACHE_BYTES` | Soft reclaim target in bytes, 128 MiB | 1 MiB–4 GiB. Unset, empty, no numeric prefix or out of range uses default. Base-10 `strtoull` accepts a trailing suffix after the numeric prefix. | Reclaim-worker initialization and separately on first use of the reclaim check, which caches it | `write.c:13059–13071,13330,13351–13362` |
| `EFS_DCACHE_DRAIN_BYTES` | Drain budget in bytes, 64 MiB | 32 MiB–1 GiB. Empty, leading minus, parse error, trailing bytes or out of range uses default. On Linux the parsed value is fitted to cgroup memory, as for the hard budget. | Once at buffer-pool initialization | `bufpool.c:16–19,386–400,417–418,426–433` |
| `EFS_DCACHE_HARD_BYTES` | Write/body budget in bytes, 256 MiB | 32 MiB–4 GiB. Empty, leading minus, parse error, trailing bytes or out of range uses default. Linux fitting can reduce the effective budgets or set them to zero and refuse body allocations. | Once at buffer-pool initialization | `bufpool.c:16–19,386–400,415–416,426–433`, `buf_memory_limit.h:152` |
| `EFS_DCACHE_READ_BYTES` | Read headroom in bytes, 64 MiB | 32 MiB–1 GiB. Empty, leading minus, parse error, trailing bytes or out of range uses default. On Linux the parsed value is fitted to cgroup memory, as for the hard budget. | Once at buffer-pool initialization | `bufpool.c:16–19,386–400,424–433` |
| `EFS_DCACHE_TRACE` | Presence, off | Off/on per presence rule | First use of cache tracing | `write.c:6840–6848` |
| `EFS_DEEP_PATH_PROF` | Presence, off | Off/on per presence rule. Checked only with `EFS_RPC_PROF` present. | First deep callback | `efs_fuse/lookup.c:619–631` |
| `EFS_FAULT_APPEND_LOSE_EVERY` | Unsigned interval, 0 (off), fault build | 0–`UINT_MAX` after cast. Base-10 `strtoul` with no end or error checks, then cast to `unsigned`. No digits gives 0, a suffix is ignored, and oversized values can truncate after conversion (overflow in `strtoul` gives `ULONG_MAX`). | Each eligible append-reservation reply | `inode_rpc.c:4155–4175` |
| `EFS_FAULT_APPEND_LOSE_MAX` | Unsigned loss count cap, 4, fault build | 0–`UINT_MAX` after cast, with 0 allowing no losses. Same unchecked conversion as `EFS_FAULT_APPEND_LOSE_EVERY`. | Each eligible append-reservation reply | `inode_rpc.c:4155–4175` |
| `EFS_FAULT_APPEND_RESERVED_STOP` | Marker path, unset/off, fault build | OS limits. Stops the process only on successful marker removal. | Each time the reservation reaches the hook | `write.c:11947–11954` |
| `EFS_FAULT_BG_REPORT_HOLD` | Presence, off, fault build | Off/on per presence rule | Each eligible background report | `write.c:4748–4756` |
| `EFS_FAULT_CREATE_ADOPT_NEGATIVE_FILE` | Marker path, unset/off, fault build | OS limits. Hook requires successful marker removal and matching adoption flags. | Each relevant lease request preparation | `inode_rpc.c:3205–3215` |
| `EFS_FAULT_CREATE_ADOPT_REPLY_FILE` | Marker path, unset/off, fault build | OS limits. Hook requires a matching successful reply and successful marker removal. | Each relevant lease result | `inode_rpc.c:3275–3287` |
| `EFS_FAULT_CREATE_REPLAY_FIFO` | Release FIFO path, unset/off, fault build | OS limits. During the first eligible retry stage an open failure or a first byte other than `R` aborts. | Each eligible CREATE retry stage | `inode_rpc.c:1123–1143` |
| `EFS_FAULT_CREATE_RETRY_FILE` | Marker path, unset/off, fault build | OS limits. Missing or inaccessible marker skips the hook. | Each eligible RPC reply check | `inode_rpc.c:1072–1085` |
| `EFS_FAULT_DRAIN_FILE` | Marker path, unset/off, fault build | OS limits. Empty skips the check. Failed existence check releases already-held fault buffers. | Each drain-fault update | `bufpool.c:550–585` |
| `EFS_FAULT_FLOCK_ADMIT_BUSY_FILE` | Counter-file path, unset/off, fault build | OS limits. Unreadable file, failed unsigned scan or zero counter skips the fault. | Each eligible lock admission | `inode_rpc.c:3060–3082` |
| `EFS_FAULT_FULL_WAIT_MS` | Unsigned milliseconds, 30000, fault-build override | 0–`UINT64_MAX` in the result. Any present string uses unchecked base-10 `strtoull`: no digits gives 0, trailing text is ignored, negative values can wrap, overflow returns `ULLONG_MAX`. | Each full-member wait limit calculation | `write.c:4912–4921`, `progress.h:129–130`, `include/efs/common.h:77` |
| `EFS_FAULT_GIVE_UP` | Chunk-index file path, unset/off, fault build | OS limits. Unreadable file, unsuccessful unsigned scan or unmatched chunk skips the fault. | Each report give-up check | `write.c:3012–3038` |
| `EFS_FAULT_MAP_TTL_MS` | Unsigned milliseconds, 200, fault-build override | 0–`UINT64_MAX / 1000` converts without overflow on a 64-bit unsigned conversion. Unchecked base-10 `strtoull` accepts a numeric prefix, no digits gives 0 and overflow returns `ULLONG_MAX`. The multiply by 1000 can wrap. | Once at first map-freshness initialization | `ops.c:698–712,733,767` |
| `EFS_FAULT_OPEN_RETRY_HOLD_FILE` | Marker path, unset/off, fault build | OS limits. Missing or inaccessible marker does not hold the pass. | Each open retry pass | `efs_fuse/open.c:1237–1244` |
| `EFS_FAULT_PLOCK_RELEASE_NET_FILE` | Counter-file path, unset/off, fault build | OS limits. Unreadable file, failed unsigned scan or zero counter skips the fault. | Each eligible POSIX-lock release | `inode_rpc.c:3063–3087` |
| `EFS_FAULT_PUT_REPLY_COLLISION` | Exact-token switch, off, fault build | Only `1` enables the fault. Any present string enables the attempt log. | Each collision check and eligible PUT-attempt log | `write.c:4885–4895,5520–5526` |
| `EFS_FAULT_REMOVE_RECV_MS` | Positive signed milliseconds, unset (ordinary timeout policy), fault build | 1–`INT_MAX` as parsed. `atoi` accepts a prefix, gives zero for no digits and has no defined overflow handling. Results ≤0 leave ordinary timeout policy. | Each eligible UNLINK/RMDIR receive | `inode_rpc.c:1363–1379` |
| `EFS_FAULT_REPLY_BUFFER` | Enum, unset/off, fault build | Exact `allocation`, `tls`, `growth`. Other strings ignored. | First reply-buffer use, separately in each including translation unit | `reply_buffers.h:57–78`, `read.c:95`, `efs_fuse/ll_run.c:16` |
| `EFS_FAULT_REPORT_FILE` | Override-file path, `EFS_FAULT_FILE` (normally `/tmp/efs/fault`), fault build | OS limits. Empty uses default. Open failure leaves the environment selector in effect. A readable file overrides it, and an empty or unrecognized directive disables withholding. | Each report-withhold check | `write.c:3310–3335` |
| `EFS_FAULT_REPORT_HOLD` | Configuration-file path, unset/off, fault build | OS limits. Failed open or fewer than two unsigned fields disables hold/fail. A missing third field gives zero slowdown. | Environment read at each report-hold check. File parsed once on first eligible check with the variable present. | `write.c:2974–3008` |
| `EFS_FAULT_REPORT_SIZE_FILE` | Selector-file path, unset/off, fault build | OS limits. Empty, failed open or failed `OMIT_SIZE` unsigned-inode scan disables omission. | Each report size-omission check | `inode_rpc.c:5047–5058` |
| `EFS_FAULT_SYMLINK_CREATE_FILE` | Marker path, unset/off, fault build | OS limits. Hook requires successful marker removal and matching symlink name. | Each eligible symlink create | `efs_fuse/namespace.c:667–674` |
| `EFS_FAULT_U1_HOLD` | Configuration-file path, unset/off, fault build | OS limits. Failed open or invalid/nonmatching file selection skips the hold. | Each relevant hold and write-request check | `write.c:47–64,116–145` |
| `EFS_FAULT_U1_PATCH_REFUSE` | Presence at mount, marker/configuration path at use, unset/off, fault build | Any present string selects ordinary write callback at startup. Runtime requires a readable path with a matching unsigned chunk selector and successful marker removal. | Once at mount startup and again at each relevant patch check | `efs_fuse/main.c:1405–1414`, `write.c:147–162` |
| `EFS_FAULT_UNLINK_REPLY_LOST_FILE` | Gate FIFO path, unset/off, fault build | OS limits. Failed open skips the fault. | Each eligible UNLINK/RMDIR reply check | `inode_rpc.c:1044–1065` |
| `EFS_FAULT_WITHHOLD` | Selector, unset/off, fault build | `ALL` or `ino:chunk` scanned into unsigned long long (0–`ULLONG_MAX`) and unsigned (0–`UINT_MAX`), respectively, with no trailing character. Failed scan or nonmatch ignores selector. Readable override file takes precedence. | Each report-withhold check | `write.c:3314–3335` |
| `EFS_FAULT_XATTR_REMOVE_REPLY_FILE` | Marker path, unset/off, fault build | OS limits. Hook requires a matching successful reply and successful marker removal. | Each eligible RPC reply check | `inode_rpc.c:1013–1042` |
| `EFS_FLOCK_DBG` | Presence, off | Off/on per presence rule | Each relevant FUSE flock call | `efs_fuse/plock_init.c:743` |
| `EFS_NUMA_NODE` | Auto/disabled/node index, `auto` | Unset, empty or `auto` selects RDMA-based detection. `none` or `-1` disables. Other text uses unchecked `atoi`: negative results skip pinning, nonnumeric strings can select 0. Nonnegative indices 0–`INT_MAX` reach the system lookup; an unavailable node is ignored, and the highest usable node depends on the system. Overflow is unchecked. | Once at mount startup if first node address parses | `efs_fuse/main.c:525–570,1149–1156` |
| `EFS_OPEN_RETRY_STATS` | Presence, off | Off/on per presence rule | Retry worker shutdown and client inode shutdown statistics, read at each site | `efs_fuse/open.c:1346`, `inode_rpc.c:5737` |
| `EFS_OPID_STATS` | Presence, off | Off/on per presence rule | First use of stats site | `inode_rpc.c:468` |
| `EFS_OPID_TRACE` | Presence, off | Off/on per presence rule | First use at each site, cached separately | `efs_fuse/open.c:552`, `inode_rpc.c:1886,2065,3227` |
| `EFS_OPID_TRACE_VERBOSE` | Presence, off | Off/on per presence rule | First use at each site, cached separately | `inode_rpc.c:521,603,1894,2038,3017,3044,3188,3938,3985,4194,4262,4485` |
| `EFS_PERF_PATH` | Output path, temp-root `efs-fuse-perf-<pid>/perf.data` (bench: `efs-bench-perf-<pid>/perf.data`) | 1–511 bytes fit the override buffer; a longer override is truncated. Empty uses default. Recorder startup failure leaves the mount running. | Once on the selected profiling startup path, only with `--perf` | `efs_fuse/main.c:578,1181–1192,1388–1394`, `efs_bench.c:597,1069,1393` |
| `EFS_PUT_PHASE_PATH` | Diagnostic output path, unset/off | With `EFS_PUT_PHASE_DIAGNOSTICS`, requires a nonempty absolute path and exclusive publication to a new file. Length including the `.init.<pid>` suffix must be under `PATH_MAX`. Empty disables. Invalid/unavailable path refuses capture and logs a warning. | Once during serving-process startup | `efs_fuse/main.c:1352–1356`, `put_phase.c:43–79` |
| `EFS_PUT_TICKET_DBG` | Presence, off | Off/on per presence rule | First ticket-owner debug use, and reread on PUT error logging | `put_ticket_owner.c:90`, `write.c:6497` |
| `EFS_READ_FRAG_PROF` | Text switch, off | Off/on per text-switch rule | Once at first eligible read-fragment profiling check | `read.c:109–113,684` |
| `EFS_REPLY_BUFFER_TRACE` | Text switch, off | Off/on per text-switch rule | First reply-buffer use, separately in each including translation unit | `reply_buffers.h:57–78`, `read.c:95`, `efs_fuse/ll_run.c:16` |
| `EFS_REPORT_DBG` | Presence, off | Off/on per presence rule | First report at the debug site | `write.c:2517–2522` |
| `EFS_RPC_PROF` | Presence, off | Off/on per presence rule. Deep callbacks additionally require `EFS_DEEP_PATH_PROF`. | First use at each site, cached separately | `efs_fuse/append.c:186–190`, `efs_fuse/lookup.c:625–629`, `inode_rpc.c:181`, `ops.c:84–89` |
| `EFS_STAGE_DBG` | Presence, off | Off/on per presence rule | First use at each stage-eviction site, and reread on epoch sweep | `stage_evict.c:545,624`, `ops.c:573` |
| `EFS_STRACE_PATH` | Output path, temp-root `efs-fuse-strace-<pid>.txt` | 1–511 bytes fit the override buffer; a longer override is truncated. Empty uses default. Recorder startup failure leaves the mount running. | Once at startup, only with `--strace` | `efs_fuse/main.c:588,1194–1200,1396–1402` |
| `-f` (foreground) | FUSE CLI switch, background | Off forks and waits for readiness. On serves in the original process. EFS consumes libfuse's parsed flag. | Once at mount startup | `efs_fuse/main.c:1298–1337,1385–1387` |
| `io_uring` | FUSE option, no EFS override | EFS recognizes the bare token or token followed by `=` in an `-o` list. If the libfuse capability stamp says `no`, presence exits 1 regardless of value. Further validation is delegated. | Once at startup | `efs_fuse/main.c:967–1009,1077–1080` |
| `max_idle_threads` | Unsigned idle-worker limit, 8 | Parsed 0 falls back to 8, then capped at effective `max_threads`. Effective 1–`max_threads`, with parser limits delegated to libfuse. | Once at mount startup | `efs_fuse/main.c:606–619,1233–1264,1438` |
| `max_read` | FUSE request size in bytes, 1048576 | EFS fixes `conn->max_read` at 1048576 during FUSE_INIT. This must match the effective mount option. EFS adds no numeric parser and libfuse enforces agreement. | Startup option parsing and FUSE_INIT | `efs_fuse/main.c:1255–1264,1415`, `efs_fuse/plock_init.c:823–834` |
| `max_threads` | Unsigned active-worker limit, 128 | Parsed 0 falls back to 128. EFS applies 1–`UINT_MAX` from the parsed unsigned field, with no extra EFS cap. Parser limits delegated to libfuse. | Once at mount startup | `efs_fuse/main.c:606–619,1233–1264,1438` |
| `nosuid` | Mount policy flag, default on | EFS leaves this token to libfuse and rejects the separate `suid` token. | Startup | `efs_fuse/main.c:1240–1252,1415` |
| `-o` | FUSE option-list argument, no user list by default | EFS scans attached and separate lists for `io_uring`, probes for `suid`, and inserts its defaults ahead of user options. FUSE parses the resulting arguments. EFS silently stops forwarding after 61 arguments beyond the mountpoint (each argument is a token, including a separate `-o`). | Startup | `efs_fuse/main.c:994–1009,1165–1179,1233–1264` |
| `--perf` | CLI switch, off | Exact token enables recording and is stripped from forwarded arguments. | Startup scan | `efs_fuse/main.c:1090–1095,1171–1193` |
| `--strace` | CLI switch, off | Exact token enables recording and is stripped from forwarded arguments. | Startup scan | `efs_fuse/main.c:1090–1095,1171–1178,1194–1200` |
| `suid` | Mount policy flag, default absent | EFS refuses a parsed `suid` token with exit 1. | Startup, before session creation | `efs_fuse/main.c:1240–1252,1277–1278` |

The 32 MiB slab floor is 256 chunks of 128 KiB at this pin
(`bufpool.c:16–19`, `include/efs/common.h:29–32`). The default temp root
for the recorder paths is `/tmp`, with `TMPDIR` read by the inline path
helper outside `src/client/` (`include/efs/tmpdir.h:14–30`).
