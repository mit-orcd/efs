# Known errors of alpha 1.0: rare defects, parked

A row is parked here by the user's decision [D67](decisions.md) (Nov 27 2026) when it is among the hardest to reproduce. The coordinator's reading of that, as a rule:

1. No reproducer fails on demand: the defect was seen a few times in thousands of operations, or only in a tight race between two clients on the same file.
2. Nothing wrong stays stored: the data on the members is correct, and the application can repeat the call.

A parked row stays OPEN in the [K register](alpha-1.0-2plus1-checklist.md) with "Blocks alpha: no" and the word PARKED in its disposition. It is listed in the release notes of alpha 1.0 as a known error. It leaves this page when it is fixed, or when it is seen again at a rate that breaks rule 1; then it blocks again. A defect that can be reproduced on demand, that returns an error to one client on a healthy cluster in ordinary use, or that leaves wrong data stored is never parked.

Each entry says, as a storage engineer would: the system call, the condition, what the call returns, what POSIX or a local file system returns, and how often it was seen.

## Parked

| Row | System call and condition | What the application gets | What POSIX expects | Seen | Stored data |
| --- | --- | --- | --- | --- | --- |
| [K215](k/K215.md) | `read()`, `write()`, `fsync()` or `close()` on a file for which a delayed first copy of an already committed publication step arrives late (around a leader change), beside a shrink or an open `O_APPEND` reservation | `read()` -1 `EBUSY`, or `fsync()`/`close()` -1 `EIO`, until a later transaction on that shard is cleaned up (60 s or more) or the appender closes | The bytes; 0 | Never on a mount; three orders shown by probes at apply level only | Correct |
| [K213](k/K213.md) | Four tests parked; the fifth, `test_k122_same_chunk`, is NOT parked: it blocks alpha 1.0 until fixed or green three times on the candidate's host (wave 672). None reaches an application: five tests failed once or a few times under load (a `write()` plus `fsync()` of 1.82 s against a test bound of 1.00 s; a trace list; a member busy inside the cluster; an `efsd` not exited 55 s after SIGTERM with a full stderr pipe; a missing statistics line) | Every call of the tests' applications succeeded with the right bytes | Nothing more | 1 of 3 gates each on fcstor007 for two tests; 8 of 199, 1 of 339 and 1 of 121 runs on amd; never on demand | Correct |
| [K337](k/K337.md) | `rename()` in a loop while members restart one at a time, a quorum always up | -1 `EIO`, once | 0 | 1 run on fcstor003 (Dec 11); 0 in 20 runs and 180 restarts since | Correct |
| [K415](k/K415.md) | `stat()` of an existing file under a create load, when the mount's first registration for the file's shard (REGISTER_ESTABLISH, sent when the mount has none for that shard and the session's owner group is the shard's group, inode_rpc.c:2832-2837) is answered BUSY by the leader's 2 s own-proposal cap and re-sent until it applies | -1 `EIO` after 30 s, once | 0 with the file's size | 1 run (wave 1020, intel2, diag build); 0 in 17 runs since on plain and diag builds; a forced 3 s stall could not be placed on the registration in 7 runs | Correct |
| [K346](k/K346.md) | `truncate()` of a 300 MiB file to 10 MiB in the seven-mount suite, with an unlanded K342 patch | -1 `EIO` or `EBUSY`, yet the file has the new size | 0, or -1 with the size unchanged | 1 of 9 runs on intel1 (Dec 12), none on devel | Correct bytes, wrong answer |
| [K350](k/K350.md) | First `write()` of a new 68 KiB fragment file on node9900's striped XFS store (el9 5.14), while the allocator works inside some regions of an aged allocation group | Returns the full count, but about 6 ms of system CPU instead of under 1 ms; one writer's rate falls to about a seventh | 0 | node9900 only; about a third of first writes in a slow region, none after; never on efs1 (6.19) | Correct |
| [K348](k/K348.md) | `fsync()` in the seven-mount suite while another call on the same file holds its append lock | -1 `EIO` after 30 s or more (the two Dec 13 sightings; `EBUSY` for the Dec 12 ones is under check: the mount log prints the internal code, not the errno) | 0 | 3 in about 60 seven-mount runs on intel1 (Dec 12-13; includes the former K394) | Not known; bytes kept in the client cache |
| [K375](k/K375.md) | `unlink()` retried with the file's current identity after a stale refusal, in `test_k126_victim` under test-long load | -1 `EIO` (status 5), once | 0, name removed | 1 of 6 runs on intel2 (Dec 13, K363 head); 0 in 20 runs since | Correct |
| [K390](k/K390.md) | `fstat()` after `pwrite()` of 1 MiB from an unaligned buffer and `fsync()` returning 0 on the same descriptor, while another mount appends with `O_APPEND` (K388 probe) | `st_size` 1,728 bytes short of the write's end (the end of the kernel's first request), once | `st_size` at least the write's end | 1 of 24 on fcstor006 (Dec 13, devel); 0 in 4,792 traced since | Not known for that write |
| [K410](k/K410.md) | `utimensat()` on a file under write when the member's PREPARE refusal repeats (one recapture, then repeated STALE) for the whole retry loop; forced by a hook, not shown on a real cluster | -1 `EBUSY` after 76.6 s (8 x 16 attempts with fixed sleeps) | 0 after the inode lock; `EBUSY` is not specified for `utimensat()` | Only with a hold hook (K128's forced case) | Correct: the times are unchanged |

## Candidates, not parked

These are open and still block alpha. They are named here because their evidence is thin, so the next result decides between fixed, parked and blocking.

| Row | Why it is a candidate | What decides |
| --- | --- | --- |
| [K255](k/K255.md): `close()` of a new file with one 4 KiB `pwrite()` blocks 27 to 29 s and returns 0 while a member sits at its quota under a fast create load; with the packer's pause lengthened to 40 s it returns -1 `ENOSPC` | Measured only with the members' stores in memory (tmpfs): 16 of 29 runs and 3 of 3 clusters at a 1 GiB quota; 0 of 15 on XFS at a far lower fill rate. What starts the packer's pause is not determined | A disk-backed run at a high fill rate; the packer's counters around a stall; what the members hold after a `close()` that returned `ENOSPC` |
| [K342](k/K342.md): `fsync()` returns -1 `EIO` after 35 s while a member holds the file's metadata report in its unit commit for 32 s (seven mounts on one host, a saturated NVMe) | Seen once in 12 runs of the test on K256's fix build, 0 in 12 on devel. An `EIO` on a healthy cluster, so not parked | A counter of what a unit commit waits on; a rate across builds on K300's test |

## Left this page

| Row | When | Why |
| --- | --- | --- |
| [K395](k/K395.md): with six members and starved accept queues, leadership hand-overs never settle and `fsync()` and `close()` return `EIO` | Dec 14, parked the same day | Seen again in the rerun with the fixed test (2 of 48 copies), the second time with `EIO` to the application; blocks alpha (fable) |
| [K347](k/K347.md): `fsync()` returns `EIO` in the seven-mount suite on a healthy cluster after a fragment upload is refused with rc -13 | Dec 13, was parked since Dec 12 | Seen in 4 of 55 runs on intel1, with the state of the bytes unknown; not rare, so not D67's. Blocks alpha 1.0 (fable, wave 551) |
| [K210](k/K210.md): `link()` sent a second time across a leader change returns `EEXIST` for the link it made | Dec 7, was parked since Nov 30 | Fixed in wave 298: the member probes the request's receipt again after the name check, so the call returns 0; the row is VERIFY. |
| [K190](k/K190.md): `read()` by client B returns the new length with blocks of zeros while client A truncates and rewrites the file | Nov 29, was parked since Nov 27 | The cause was found and it fails on demand: 9 such reads in 6 runs of 150 s on a healthy cluster, and with client A killed before its resend the size stays over a chunk never stored. It blocks alpha; the first of two fixes landed in wave 158. |
| [K184](k/K184.md): `open(O_CREAT)` returns `EIO`, and two `open(O_CREAT\|O_EXCL)` of one name both succeed, while a directory is being spread | Nov 27, parked for some hours | It fails on demand in a build that spreads a directory at 64 entries, and wrong state stays behind. Both break the rule above, so it blocks again. A fix is written and in review |
| [K106](k/K106.md): `fsync()` or `close()` returns `EIO` while one of three members hangs | Nov 27, was a candidate | 0 of 30 runs failed on the fix, so the row is VERIFY. What is left (the member hangs late in the commit step: `EIO` after 21 s) fails when timed on purpose, so it is not parked; it is owed with [K171](k/K171.md) |
| [K170](k/K170.md): `write()` returns `ENOMEM` when the client's write cache is full | Nov 27, was a candidate | The comparison on node9900 proved nothing (old build 2 of 48, devel 0 of 48), and a unit probe shows two kinds of write that still return `ENOMEM` and two more read from the code that return `EIO`. It stays open and blocks |
