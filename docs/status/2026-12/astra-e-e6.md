# Astra E6 · Everyday tools

Measured on `fstor007` on December 23, 2026, using the stock E0 cluster over TCP
(`10.1.223.66:23840`, `:23841`, `:23842`; handoff #780, reply #5409).
The client used the existing build at `/home/erbmi1/efs/src/f3ef950d96c3-astra`.
The source input was a Git tar archive of
`f3ef950d96c3d615e9942f61d5509883f5839c8d`, SHA-256
`1194dedf1405fc978e0acb3be064eb1b0c27faf7ce81bc3aeaf2eca0dd4d653a`.

Commands ran once per filesystem, local first, with `LC_ALL=C`. Times are
elapsed seconds on shared hosts. Result cells give the process exit status
and elapsed time. A command-line diagnostic is recorded where available.
Relative operands resolve inside each test root unless noted. Git commands
ran in `src` with matching identity and dates. `make all` ran in a fresh
`build` extraction with `MAKEFLAGS=-j4`. Sort read the same deterministic
1 GiB input on each filesystem and used a 64 MiB buffer with `sort-tmp`
inside the test root. The run used Python 3.9.25.

| Check | Exact call | EFS result | Local result | Comparison |
| --- | --- | --- | --- | --- |
| Extract source archive | `tar xf /data1/efs/runs/astra-e-e6/source.tar -C src` | 0, 98.743 s | 0, 0.319 s | Same. Extracted tree diff returned 0 (excluding the later fixture .git). |
| Archive the extracted source | `tar cf roundtrip.tar -C src .` | 0, 26.082 s | 0, 0.169 s | Same extracted contents (diff 0). Different raw tar SHA-256. |
| Copy the source tree | `cp -a src copy` | 0, 127.288 s | 0, 0.622 s | Same. Copy tree diff returned 0. |
| First sync | `rsync -a --itemize-changes src/ sync/` | 0, 188.035 s | 0, 0.622 s | Same. Both reported 8,025 items, and the final sync tree diff returned 0. |
| Second sync | `rsync -a --itemize-changes src/ sync/` | 0, 8.337 s | 0, 0.117 s | Same. Zero itemized changes on both; final sync tree diff returned 0. |
| Initialize a repository | `git init -q -b main` | 0, 0.270 s | 0, 0.011 s | Same. Both initialized main and produced the same commit in the subsequent checks. |
| Stage the source | `git add -f -- .` | 0, 117.929 s | 0, 2.078 s | Same staged tree ID, `8e954dcdbe37bda486e08f780c336bbb9f5697af`. |
| Commit staged source | `git commit -qm 'E6 fixture'` | 0, 16.347 s | 0, 0.168 s | Same commit ID, `fc9f39f7bd8efc965cec39685d91e5dd547d962d`. |
| Read worktree status | `git status --porcelain=v1` | 0, 1.424 s | 0, 0.018 s | Same. Both porcelain outputs were empty. |
| Build the EFS source | `make all` | 0, 81.373 s | 0, 46.568 s | Same exit status. SHA-256 differed for all four checked binaries. Compile logs show separately generated build timestamps. |
| Create virtual environment | `python3 -m venv venv` | 0, 25.009 s | 0, 2.077 s | Same exit status. Tree diff returned 1 and showed absolute environment paths and binary bytecode differences. |
| Create and read 100,000 SQLite rows | `sqlite3 test.db 'CREATE TABLE sample(n INTEGER PRIMARY KEY); WITH RECURSIVE s(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM s WHERE n<100000) INSERT INTO sample SELECT n FROM s; SELECT n FROM sample ORDER BY n;'` | NOTRUN (sqlite3 executable absent from PATH) | NOTRUN (sqlite3 executable absent from PATH) | No comparison. |
| SQLite via Python (default) | `python3 sqlite.py SIDE default DB_DIR` | 0, 0.145850 s, `delete`, 100,000 rows | 0, 0.061945 s, `delete`, 100,000 rows | Same mode and ordered-row SHA-256. |
| SQLite via Python (WAL) | `python3 sqlite.py SIDE wal DB_DIR` | 1, 0.055092 s. PRAGMA returned `wal`; `CREATE TABLE` raised `OperationalError: disk I/O error` (errno unavailable). Insert, commit, and read NOTRUN | 0, 0.063858 s, `wal`, 100,000 rows | Different outcome. Traced EFS repeat exited 1 in 0.078765 s. First database syscall error was `mmap` with `MAP_SHARED` on `wal.db-shm`, returning `ENODEV`. |
| SQLite via Python (EXCLUSIVE before WAL) | `python3 sqlite.py SIDE exclusive DB_DIR` | 0, 0.192341 s, `exclusive`, `wal`, 100,000 rows | 0, 0.073436 s, `exclusive`, `wal`, 100,000 rows | Same ordered-row and database SHA-256 on both filesystems. |
| Sort 1 GiB | `sort -S 64M -T sort-tmp sort-input -o sorted` | 0, 67.475 s | 0, 15.266 s | Same input SHA-256 and same sorted output SHA-256. |
| Write and sync 32 MiB | `dd if=/dev/zero of=dd-output bs=1M count=32 conv=fsync` | 0, 0.118 s | 0, 0.068 s | Same. Both wrote 33,554,432 bytes and output SHA-256 matched. |

The sorted output SHA-256 was
`0b886891a09e9b207d8cc4cd822e851e26c7fe56da621bd68673b01c4d3a8dca`.
The synced write output SHA-256 was
`83ee47245398adee79bd9c0a8bc57b821e92aba10f5f9ade8a5d1fae4d8c4302`.
Tree comparisons used `diff -r --no-dereference` and covered paths, regular
file contents, and symlink targets. The two round-trip archives were
extracted into separate local directories before comparison.

Retained paths on `fstor007`

- EFS data under `/e6/`, accessed during the run through
  `/data1/efs/mounts/astra-e-e6/e6`.
- Local data at `/data1/efs/runs/astra-e-e6/local`. The parent run directory
  also holds `source.tar`, the sort fixture, and both round-trip extractions.
- Runner, `results.jsonl` (per-call status, time, and full checksums), command
  output, tree diffs, and mount logs at `~/orcd/scratch/efs/astra-e-e6`.
- Client temporary directory at `~/efs/astra-e-e6-tmp`.

## SQLite follow-up

After C's all-clear (#5554), the follow-up used Python's standard-library
`sqlite3` linked against SQLite 3.34.1 on fresh databases.
After querying the default journal mode or requesting WAL, the runner created
`sample(n INTEGER PRIMARY KEY)`, inserted the integers 1 through 100,000 with
the same recursive CTE per run, committed, and read all rows with
`SELECT n FROM sample ORDER BY n`. It checked each value and hashed the ordered
decimal values with one newline after each. The expected SHA-256 was
`b2bc7d3f8b652d2ec96865b68ad8f80e22cca174abe1aed7889e242a747d590f`. Wall time includes opening and closing the connection. The two default
database files also matched, with SHA-256
`1e7eff232709fa0cb4438456a63bc607f05c6f3476975647d95e2a5762b1cb9f`.

Retained SQLite evidence on `fstor007`

- Fresh EFS directory `/e6/sqlite-followup/` through the follow-up mount
  `/data1/efs/mounts/astra-e-e6-sqlite`.
- Local databases under `/data1/efs/runs/astra-e-e6-sqlite/local`.
- Runner, result JSON, SQL diagnostics, mount logs, and SHA-256 manifest at
  `~/orcd/scratch/efs/astra-e-e6-sqlite`.
- Follow-up client temporary directory `~/efs/astra-e-e6-sqlite-tmp`.

Evidence manifest SHA-256 was `5305ce95468d78b410cea7bd63f5aa6e7940a880e5c397aa581e27e0b478eef1`.

### WAL trace and EXCLUSIVE-before-WAL

The EFS WAL repeat used
`strace -f -e trace=mmap,open,openat,fcntl,ftruncate -y -o efs-wal.strace`
around the Python runner. The first failed syscall in the trace was an
unrelated Python startup lookup of `/usr/bin/pyvenv.cfg` with `ENOENT`.
SQLite opened `wal.db-shm` and successfully truncated it to 3 bytes. The
first database-related failure, at trace line 247, was this call:

```text
mmap(NULL, 32768, PROT_READ|PROT_WRITE, MAP_SHARED, 5</data1/efs/mounts/astra-e-e6-wal/e6/sqlite-wal-trace/wal.db-shm>, 0) = -1 ENODEV (No such device)
```

The exclusive case ran `PRAGMA locking_mode=EXCLUSIVE` before
`PRAGMA journal_mode=WAL` on each fresh database. The ordered-row SHA-256
matched the earlier successful runs. The two exclusive database files also
matched, with SHA-256
`151375ae2caa04fe7848e7184d76c34a415318f5ab9375a2fadd0720b1588fb0`.

Retained trace evidence on `fstor007`

- EFS data at `/e6/sqlite-wal-trace/` through the dedicated mount
  `/data1/efs/mounts/astra-e-e6-wal`, which stopped cleanly.
- Local database at `/data1/efs/runs/astra-e-e6-wal/local/exclusive.db`.
- Runner, trace, per-run JSON, shutdown log and checksums at
  `~/orcd/scratch/efs/astra-e-e6-wal` and client temporary directory
  `~/efs/astra-e-e6-wal-tmp`.
- Trace SHA-256 `f6a0b8711d550406d9192c2066b8b896bb569c822afd99c0a0cf21066ebffddc`.
  Manifest SHA-256 `1eeb60cd7df13b84279f21553ec3edb5fcce0076db4a35d9ec22ad6b1a27dc80`.
