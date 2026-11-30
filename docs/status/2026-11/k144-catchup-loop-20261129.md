# K144: loop of the E3 catch-up test under load after the Nov 29 sighting (Nov 29 and 30 2026)

Purpose: reproduce [K144](../k/K144.md) (blocks alpha) again and capture the first wrong read. Facts only, no fix, no
product change. Earlier attempt: [Nov 20](k144-returning-read-20261120.md).

Verdict: **REPRODUCED twice** (Nov 30), and the second time **the wrong bytes are the reading process's own memory, not
data from efs**: a `fork()` in that process overlapped the `read()`, and the wrong range ended at the returned buffer's
next page boundary ([the second hit](#the-second-hit-nov-30-the-buffers-page-and-a-fork)). The same shape is
[reproduced on demand](#fork-during-a-read) with no efs fault. That the first hit and the four earlier sightings are
the same thing is **inference**: each fits (the reading process forks meanwhile, Python 3.9, a RHEL 9 kernel), but
their buffer addresses were not recorded. No store written on purpose is needed: a multi-threaded reader on one
`malloc` arena got 52,572 wrong reads of 240,800 while forking, none of 295,746 with `posix_spawn`. The first hit: one
wrong read in the 4,742 rounds (949 runs) of series 1 to 6 on three hosts, with stores, logs and bytes kept
([below](#the-hit-nov-30-in-posix-terms)). The loops wrote less than the Nov 29 failing run
([rates](#write-rate-against-the-failing-run)). Outside efs the same trials fail on a small FUSE file system with direct
I/O and, in one of the cells, on NFS 4 with `O_DIRECT` on the same RHEL 9 kernel
([controls](#outside-efs-the-same-trials-on-other-file-systems)); a 7.0 kernel did not show it. With the test harness
no longer copying the process, the loop that gave wrong reads gave none
([harness change](#the-harness-change-test-processes-no-longer-forked-by-copy)); with that harness the test's forking
shape then ran [655 rounds with no wrong read](#one-whole-run-traced-and-clean-rounds-of-the-forking-shape).

## The hit (Nov 30), in POSIX terms

Run 55 of the first E3 loop of series 6 (`fcstor013`, `587e15d2c`), round 3, 08:20:29 UTC:

- Call: open and `read()` of a whole acknowledged file (`r3/w0-00001`, 47,831 bytes) through a new mount on member 2,
  after its `SIGTERM` restart: the read returned about 0.40 s after the member logged `raft-host: up` (08:20:28.925),
  1.22 s on the test's clock, which starts when the restart call returns.
- Returned: success, 47,831 bytes. **Bytes 0 to 2,895 are bytes 0 to 2,895 of `r3/w2-00000`** (another file, 55,750
  bytes); bytes 2,896 to the end are the written ones. No errno.
- Expected: the written bytes, or a wait or an error.
- `r3/w2-00000` is the file the same mount had read immediately before. The wrong `read()` was the mount's **second**
  read of `r3/w0-00001`: the first, among its 28 earlier successful reads, returned the written bytes.
- A further read on the same mount, made right afterwards, was right; so was a read through the surviving member's mount.
  Both mounts gave inode 16885, the size 47,831 and the same mtime.
- The probe mount's log holds no line between `fuse serving` and its unmount: no retry, timeout or error.
- In the stores, each of the two files has its fragment 0 on node 4, fragment 1 on node 1 and fragment 2 on node 2 (the
  returning member), and each file's first bytes were found at the start of its fragments 0 and 2.

Not shown by this hit's captures (for what the later hit and reproductions show, see
[above the sighting](#the-second-hit-nov-30-the-buffers-page-and-a-fork)): where the 2,896 bytes were taken from (a client buffer still holding the previous reply, a reply that arrived
late into a reused buffer, or a server), which fragment replies the mount used, which read path answered, what the
member's read gate saw (Raft indices were sampled after the read: member 2, group 0, applied 12,809 of a leader's commit
12,828), and whether the Nov 29 sighting was the same thing. That one read a file of the same size, also got the full
length, wrong from offset 0, and a right second read; its bytes were not kept.

### What the kept bytes, stores and logs show

- **Bytes.** The wrong range starts at 0 and ends at exactly 2,896: no byte on either side agrees by chance. Probes of
  24 bytes at offsets 0, 1,436, 1,448 and 2,872 of the wrong range were looked up at any offset of all 45,000 payloads
  of the run's name space (the wanted file's included): each occurs only in `r3/w2-00000` at the same offset. No XOR of
  two payloads explains the start, there is no zero run (6 zero bytes) and no header in front. Neither 2,896, 1,448 nor
  1,200 occurs as a word in `src/` or `include/` of `587e15d2c`, and no log of the run contains 2,896 or 1,448
  (loopback MTU 65,536).
- **Stores.** All three fragments of inode 16885 (nodes 4, 1 and 2) and of inode 12789 are byte-exact (D1 the file
  padded with zeros, D2 zeros, P equal to D1), one generation each, written at 08:20:23.451 and .482, before member 2's stop
  (it relinquished leadership at .643), and not modified since (mtime equals ctime). So the stored data is right; the
  wrong bytes arose while serving or receiving that one read.
- **Member logs.** After the restart no member log names either inode or generation. Member 2: started 28.867,
  `raft-host: up` 28.925, catch-up applies to 29.128, query restore to 29.243, the read at 29.320, a rebuild of another
  file's fragment onto it at 29.655, no `BUSY`, `NOT_PRIMARY` or closed-connection line. The packer's minimum age is
  60 s and the garbage collector removed nothing.
- **Not recorded:** which fragment requests the read made and who answered, bytes and timing of replies, whether parity
  was asked, new connections between the two reads, FUSE `READ` offsets and sizes, which client path answered. The mount
  log has no `read reply zero-copy active` line, so no read on it took that path.
- **Against the passing rounds of the run** (all `SIGTERM`, membership fetched from node 1): the probe mount started 128,
  42 and 72 ms after `raft-host: up` in rounds 1 to 3 and was serving after 132, 97 and 128 ms; rounds 1 and 2 had 30
  and 15 probe reads, all right; round 3 had 28 right ones, then the wrong one 395 ms after the member was up.
- **A reading tried and refuted:** the client's reply buffer and the decode scratch both take slot 0 of
  `reply_buffer_get`, but [`reply_buffers.h`](../../../src/client/reply_buffers.h) keeps its state `static`, so the two
  files have separate buffers (the tested `efs-fuse` has two `reply_buffers_key` symbols).
- **Placement, all 29 reads of the probe mount** (kept stores): only the five files written before the restart
  (23.443 to 23.485) have a fragment on member 2: `r3/w0-00000` none, `r3/w1-00000` and `r3/w1-00001` their D2,
  `r3/w2-00000` and `r3/w0-00001` their parity (both: D1 node 4, D2 node 1). The newest files (29.059 to 29.189, all
  over 64 KiB) have none there. Four of the five known wrong reads are of a writer's first or second file (`-00000`,
  `-00001`; the exception is `r1/w1-00651`).
- **Reads traced in other runs, all of them right** (30 mounts under `strace`,
  [`trace_reads.py`](../../../scripts/evidence/k144/trace_reads.py)): each read of a file under 64 KiB, first (249) and
  repeated (249), was received from two members, on each 4, 1, 1, 32 and 65,536 bytes; no receive of 2,896 bytes. This
  says nothing about the hit's own read, which was not traced.

## The second hit (Nov 30): the buffer's page and a fork

Forking loop (`K144_SHAPE=6 K144_SHAPE_FORK=1`, `fcstor013`, `587e15d2c`), run 4, round 1, member 3 after `SIGTERM`,
09:29:08 UTC. Capture as changed that morning: it records the returned buffer's distance to its next 4,096 boundary and
the child processes overlapping the read.

- Call: open and `read()` of acknowledged `r1/w0-00000` (24,074 bytes) through a new mount on the returning member,
  while a second thread of the test ran `efs-mgmt raft-status` in a loop.
- Returned: success, 24,074 bytes, no errno. **Bytes 0 to 831 wrong, bytes 832 to the end the written ones** (3 of the
  first 832 agree by chance).
- **The buffer's distance to its next page boundary: 832.**
- The read took 8.9 ms. Two children overlap it: one started 10.7 ms before and ended 3.9 ms into it, one started
  4.9 ms into it.
- The 832 wrong bytes are eleven lines of a mount table (`/dev/md0 / xfs rw,...` to `fusectl /sys/fs/fuse/c`), no
  file's payload. The test process reads `/proc/mounts` itself when it closes a mount (`Mount.mounted()`, 0.6 s
  earlier); that these are those bytes left in its heap is inference.
- A second read on the same mount and a read through the writers' mount were right; same inode.
- Expected: the written bytes.

Kept (the directory until it was pruned, below): the run's work directory on `fcstor013` (`/tmp/efs-facts-k144/run/vol-fork/e3-1/efs-e3c-4mu9670f`),
`~/efs-artifacts/k144-20261130/fcstor013/vol-fork/`: `hit-1-4.tar.gz` (sha256
`72301a86f96695776af57224a38f92d89551a8805c89ce274ba06b32524a10b7`), `hit-1-4-capture/` (`1.got`
`e5b7eb3421a2c0315fd96994e4383532524bb70182c5eeaeb719df532f77510c`, `1.json`
`5c29f77bed134063de9d3872c76d4a99416fbcbe435825158f130c16f8641f1e`). This hit's stored fragments were not compared.

## fork() during a read

`open(2)` of the Linux manual says `O_DIRECT` I/O must never run concurrently with `fork(2)` when the buffer is in a
private mapping (the heap included): the parent can be left with a copy of a page made before the data arrived. efs sets
direct I/O on every regular file's open (`fuse_fi_direct_io` in
[`efs_fuse/open.c`](../../../src/client/efs_fuse/open.c), read at `587e15d2c`).

| host | its wrong reads | kernel | Python | the test's `subprocess.run` | FUSE page references |
|---|---|---|---|---|---|
| `fcstor013` | Nov 30, both | 5.14.0-687.39.1.el9_8 | 3.9.25 | a real fork (`strace`: `clone` without `CLONE_VM`) | `fuse.ko` imports `iov_iter_get_pages2` |
| `fcstor007` | Nov 29 | 5.14.0-687.39.1.el9_8 | 3.9.25 | not traced (same Python) | same import |
| `fstor007` | Nov 19, three | 5.14.0-687.66.1.el9_8 | 3.9.25 | not traced (same Python) | same import |
| `amd` | none in 555 rounds | 7.0.0-43-generic | 3.14.4 | `clone3` with `CLONE_VM` and `CLONE_VFORK`: nothing becomes copy-on-write | built in; see the forced test |

Values read on Nov 30; the sighting hosts had not rebooted since their sightings. All five wrong reads before the second
hit are the E3 prober's assertion (`returning member N served wrong reads`, in each kept log), none from `verify()`.

**Forced, per kernel** ([`fork_read.py`](../../../scripts/evidence/k144/fork_read.py), sha256 `40b6bd035ffe...aea3`;
`587e15d2c` built on each host; 3 members, one mount, two files with the first hit's names and sizes): `preadv()` of the
47,831-byte file into private anonymous memory at byte 1,200, filled beforehand with random bytes efs never saw, while
`efs-fuse` is held by `SIGSTOP`; during the call a child is started and/or the program stores one byte in the buffer.
"Wrong" is success with the full count and no errno, and part of the range still holding the old bytes.

| during the call (100 trials each) | el9: `fcstor013` 5.14.0-687.39.1, `fstor007` 5.14.0-687.66.1 | `intel2` el10 6.12.0-211.67.1 | `amd` 7.0.0-43 |
|---|---|---|---|
| `fork()`, store in the first page below the range | **100 wrong on each: bytes 0 to 2,895 old** | 100 right | 100 right |
| `fork()`, store just past the range, in its last page | **100 wrong on each: bytes 43,856 to 47,830 old** | 100 right | 100 right |
| `fork()`, store inside the range, a middle page (an application bug) | **100 wrong on each: that page (bytes 19,280 to 23,375) old**, the stored byte kept | 100 right | 100 right |
| each of those stores after `posix_spawn()` | 100 right each | 100 right each | 100 right each |
| nothing; `fork()` alone; each store alone (three places) | 100 right each | 100 right each | 100 right each |
| `fuse.ko` imports | `iov_iter_get_pages2` | `iov_iter_extract_pages` and `iov_iter_get_pages2` | built in, not examined |

So the el10 and 7.0 kernels did not show it. That their FUSE direct I/O pins the pages (`iov_iter_extract_pages`), where
el9 only takes a reference, is the explanation by the symbols on `intel2`; which function calls which was not read.
Python was 3.9.25 (el9), 3.12.15 (`intel2`) and 3.14.4 (`amd`); the child in this test is `os.fork()` on all.
An earlier version (sha256 `6d9d30429f27...735f`, first-page store only) gave the same on `fcstor013` (100 of 100 wrong,
controls right) and on `amd` all right for `none`, `fork`, `store` and `fork` then store; its `posix_spawn` variant on
`amd` deadlocked the script (the child's exec waited for the stopped `efs-fuse` while Python held its interpreter lock),
which the later version avoids by calling `posix_spawn` through the C library.

**Widened, nothing held but the other members**
([`fork_wide.py`](../../../scripts/evidence/k144/fork_wide.py), sha256 `f1ec2659ffa6...634c`, `fcstor013`):
`readv()` held for 1 s by `SIGSTOP` of members 2 and 3, a second thread starting children in a loop (about 850 `fork` or
3,000 `posix_spawn` per read), the buffer filled with the other file's bytes beforehand.

| buffer, 100 reads each | children by | wrong reads |
|---|---|---|
| new heap buffer per read, nothing stored near it on purpose | `fork` | 0 |
| | `posix_spawn`; none | 0; 0 |
| new heap buffer, file read in behind a 64-byte header that another thread keeps storing to | `fork` | **100** (97: the first page old from the start of the data; 3: the first and the last page) |
| | `posix_spawn`; none | 0; 0 |
| one page-aligned private mapping, read from its start | `fork` | 0 |

The committed `fork_wide.py` (sha256 `11eec78dfcc5...818c`) differs from the one measured above only in starting its
`posix_spawn` children through the C library and sharing helpers with `fork_read.py`; its smoke on `fstor007`, 6 reads
per row, gave the header-and-`fork` row 6 of 6 wrong and the other six rows 0.

**Natural, nothing held, no store written on purpose** (`fork_read.py`, second part: one thread loops
`Path.read_bytes()` over the two files and compares, three threads allocate and drop heap buffers, the main thread
starts the test's `efs-mgmt raft-status` in a loop, first by `subprocess.run`, then by `posix_spawn`). A wrong read is
success, the full length, other bytes.

| host, script sha256, seconds per row | glibc `malloc` arenas | children by | reads | children | wrong reads |
|---|---|---|---|---|---|
| `fcstor013`, `6d9d30429f27...735f`, 600 | default | `subprocess.run` (fork) | 72,168 | 233,590 | 0 |
| | default | `posix_spawn` | 167,402 | 563,526 | 0 |
| | `MALLOC_ARENA_MAX=1` | `subprocess.run` (fork) | 240,800 | 256,518 | **52,572** |
| | `MALLOC_ARENA_MAX=1` | `posix_spawn` | 295,746 | 623,927 | 0 |
| `fstor007`, `40b6bd035ffe...aea3`, 60 | `MALLOC_ARENA_MAX=1` | `subprocess.run` (fork) | 20,980 | 20,269 | **104** |
| | `MALLOC_ARENA_MAX=1` | `posix_spawn` | 33,434 | 39,146 | 0 |
| | default | `subprocess.run` (fork) | 19,752 | 18,798 | 0 |
| | default | `posix_spawn` | 29,918 | 39,540 | 0 |

Where the bytes were wrong: `fstor007`, by 4,096-byte pieces of the buffer, 101 the last page only, 2 the first only,
1 the last page with the other file's bytes in it. The first version records only the shortest wrong start: in its 20
most frequent shapes (38,516 of the 52,572) the wrong bytes reach the file's last byte. That heap neighbours in the same
arena are what stores into the buffer's page is inference (stores were not traced). The `fcstor013` run shared the host
with the forking E3 loop (load average about 54 at its start). Natural run on `intel2`: NOTRUN.

**Newer kernel** (`amd`, 7.0.0-43-generic, Python 3.14.4, `587e15d2c`, `MALLOC_ARENA_MAX=1`, 600 s per row, the
committed `fork_read.py`, sha256 `04cc8970fc11...7745`, which makes `subprocess.run` copy the process there):

| children by | reads | children | wrong reads |
|---|---|---|---|
| `subprocess.run` (copying `clone`) | 395,422 | 377,061 | 0 |
| `posix_spawn` | 507,206 | 939,968 | 0 |

The forced control before it was one trial (`fork()` and a first-page store: right). That the children of the first row
were copies is not traced in this run (under `strace` the setuid `fusermount3` cannot mount); the same call traced
alone on the host gives `clone` without `CLONE_VM`, and without `preexec_fn` `clone3` with `CLONE_VM` and
`CLONE_VFORK`:

```bash
strace -f -e trace=clone,clone3,vfork python3 -c "import subprocess; subprocess.run(['/bin/true']); subprocess.run(['/bin/true'], preexec_fn=lambda: None)"
```

Binaries: `efs-fuse` `b8923714a25be77bcdd1d533571bc93617e166822d7f7e29b4b7e083098c79a6`, `efs-mgmt`
`37fac2d3fbae6e7af9358de3ad15feea713ae4954bf76f48996badc62471880b`, `tests/faults/efsd`
`4c6cf02fdbee81737c5cab8dbef989bcab737114b0dd0b83fca9044febb278b1`. Logs:
`amd:~/efs-artifacts/k144-20261130/amd-natural/`, `SHA256SUMS` sha256
`dcd5ed958bd3d74d2b34bb5a9a165750147c5060192fa02b6621069040890d02`. So the loop that gave 52,572 wrong reads on
`fcstor013` gave none on 7.0.

What this shows and does not. On the RHEL 9 kernels tested (5.14.0-687.39.1 and .66.1) a program that forks while one
of its threads reads from an efs mount can get, with success and the full count, the earlier content of its own memory in
a partial page of the buffer (the first or the last) when it stores into that page while the read is in flight, and in a
whole middle page when it stores into the buffer itself (its own error). A multi-threaded Python reader on one `malloc`
arena did it with no store written on purpose; with default arenas the same loop did not (0 of 91,920 reads on two
hosts), which bounds nothing for another program. The same loops with `posix_spawn` instead of `fork` gave no wrong read.
`intel2` (el10, 6.12) and `amd` (7.0) did not do it in the forced test. For the second hit the page boundary, the fork
and bytes that no file holds are measured; that `efs-fuse` replied with the right bytes there is inference (it was not
traced). For the first hit (2,896 is a multiple of 16, as a heap buffer's remainder is; the previous file's bytes where
a freed buffer is reused) and the four earlier sightings it is inference.

Identity of the forced and natural runs: `587e15d2c` built on each host (`fcstor013`: the series 6 rebuild below).

| binary | `fstor007` | `intel2` | `amd` |
|---|---|---|---|
| `efs-fuse` | `11167852f3959f2ea77aac301a8159f8df26172b68cb1ba4b7098cb2b07946cd` | `9b5bf6bff64736c97865362af15e728d45de8f3162e917a6a52ddec3122b60bf` | `7c6c4d143be343fdee31818efc672d91cbc3c154d99e01e539081469be17f9f9` |
| `efs-mgmt` | `e3aac8b134a56a4dfefab6d261421c30eb20054c1539c634e51000d3022c3f60` | `5e3a8ef245605fc702836bf4f6887e37fd5f4fbd4f3f02d25266135340306147` | `ece990d70965cd297577642e1e50a23aaf4748d869a6ab83c8da7c88f77c4b0c` |
| `tests/faults/efsd` | `676fd3553d891ae6bdaded635e1da22c3ac50b6aecfa1e3eb1bb031abd6acbce` | `40ea4d2af01fc814662b9f315779fc02b1707d0e230a67f889f0932806d95111` | `675bbdee8c282dadb99055e0612e73b37c327360c4a725d97c12a194967626e7` |

Logs, each directory with `SHA256SUMS` (sha256 of that file):
`fcstor013` and the ORCD shared home, `~/efs-artifacts/k144-20261130/`: `matrix/` (forced on `fcstor013` and
`fstor007`, the `-v2` files; natural on `fstor007`) `81f9bee4004bd1528b6de8b6416056701367a87047a475ac966fa50178742307`,
`fcstor013/fork-read/` `3d6eac33368d9c5f58a21026e9f7a48c5a5b9a9388c7a73a76c3e4e25e17ab59`, `fcstor013/fork-wide/`
`1cbc2f99f1b789ffde80e9d8887fe7c54000f80a9c4cfec89b2daa8bfa903a63`;
`amd:~/efs-artifacts/k144-20261130/amd/` (`matrix-amd-v2.*`; the other `matrix-amd.*` is the deadlocked earlier
version) `cbd27f8aa40f5c75ca7c930cc4a2f23ebd3df077afa2fbdb868a03f267e83d5e`;
`intel2:~/efs-artifacts/k144-20261130/intel2/` `772979237fb4cbc40bd352fe57e6ec41641c3cb01b2f0ff7f975069accf3756f`.

A harness that must not meet this can start children with `posix_spawn` or read in a process that starts none
([the harness change](#the-harness-change-test-processes-no-longer-forked-by-copy)); [K214](../k/K214.md) was opened
for the application side, which was [already recorded](#recorded-before-w121-k10-d40). The committed `fork_read.py`
(sha256 `04cc8970fc11...7745`) differs from the one measured above in what its `forced()` function accepts (buffer
offset, open flags, a callback; added for the [controls](#outside-efs-the-same-trials-on-other-file-systems)) and in
the natural loop's first row, which now calls `subprocess.run` itself and copies the process on 3.10 and later too. Reproduction, from the root of a built tree: forced on
every host with `fork_read.py 0` (`TRIALS=100`), natural with `TRIALS=1 VARIANTS=fork+store-before fork_read.py 60`
under `MALLOC_ARENA_MAX=1`.

```bash
TRIALS=100 unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u scripts/evidence/k144/fork_read.py 0"
```

```bash
MALLOC_ARENA_MAX=1 TRIALS=1 VARIANTS=fork+store-before unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u scripts/evidence/k144/fork_read.py 60"
```

```bash
unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u scripts/evidence/k144/fork_wide.py 100"
```

On a host without user namespaces, run each through
[`gate_ports.py`](../../../scripts/evidence/k185/gate_ports.py) with `EFS_EVIDENCE_PORTS` set to free ports (`amd`:
18600 to 18699, `EFS_EVIDENCE_REUSE=1`).

Pruned Nov 30 after the row went to VERIFY (coordinator's ruling): that work directory and the first hit's
(`/tmp/efs-facts-k144/run/vol1/e3-1/efs-e3c-pt41dvz8`) are removed from `fcstor013`. The two hit archives are kept until
the row is VERIFIED: each opened, matched its sha256 on this page and held the same files as its directory (`tar -d` before
removal: only owner and group differ, from the loop's user namespace); `PRUNED.txt` lies beside each.

## Recorded before: W121, K10, D40

Found on Oct 16 on the same el9 kernel (5.14.0-687.39.1) and written up as
[W121](../2026-10/orcd-w121-fork-read-20261016.md): reader threads beside `fork()` got 86,629 wrong reads of 433,368,
with `posix_spawn` 0 of 486,164; the FUSE daemon was traced to reply with the right bytes. [K10](../k/K010.md) is
DECIDED by [D40](../decisions.md#d40--alpha-10-scope-decisions-taken-oct-23-user-in-one-pass): a known limitation of
alpha 1.0, documented with its trigger ([row P2](../../using/alpha-1.0-posix.md)), no client workaround. It names the
upstream fix `738adade96b2` ("fuse: Fix missing FOLL_PIN for direct-io"); its reproducer is
[`fork_repro.py`](../../../tests/live/orcd_raft_kv/fork_repro.py). So the second hit, and by inference the other five
wrong reads, are W121 met by a test process that was never isolated from it. New here: which page of the buffer and
which store it takes, the same trials on el10 6.12 (whose `fuse.ko` imports the pinning call) and on 7.0 (0 of 100;
other kernel versions, not one kernel with and without the patch, so W121's A/B remains open; `fork_repro.py` itself was
NOTRUN on them), and the controls below.

## Outside efs: the same trials on other file systems

[`fork_other.py`](../../../scripts/evidence/k144/fork_other.py) (sha256 `5a7ba83e6b21...0b33`) on `fcstor013`
(5.14.0-687.39.1.el9_8, Python 3.9.25, transparent huge pages `never`), 100 trials per cell:

- **FUSE, not efs:** [`tinyfs.c`](../../../scripts/evidence/k144/tinyfs.c) (sha256 `1a6d377bd0a1...2a9f`), one
  read-only file of 47,831 bytes served from memory by libfuse, with `direct_io` and, as a second run, with the page
  cache. The read is held by `SIGSTOP` of that process, as in the efs trials.
- **Local file system:** a file of 64 MiB less 1,000 bytes on xfs (`/dev/md0`) and on NFS 4, opened with `O_DIRECT`,
  read into the buffer at byte 1,536. `O_DIRECT` requires 512-byte alignment there, which still leaves bytes 0 to 1,535
  of the first page free for the program's own data, so the sharing that efs readers meet is possible. Nothing holds the
  read: a trial counts only if the page the store concerns did not yet hold the file's bytes after the child and the
  store (NOTRUN otherwise).

| during the call | FUSE `direct_io` (tinyfs) | FUSE page cache (tinyfs) | xfs `O_DIRECT` | NFS 4 `O_DIRECT` |
|---|---|---|---|---|
| nothing; `fork()` alone | right | right | right | right |
| store alone, first page / middle page | right | right | NOTRUN | NOTRUN (1 first-page trial counted: right) |
| store alone, last page | right | right | right | right |
| `fork()`, store in the first page | **100 wrong: bytes 0 to 2,895 old** | right | NOTRUN | NOTRUN |
| `fork()`, store past the range, last page | **100 wrong: bytes 43,856 to 47,830 old** | right | right | **100 wrong: the last 536 bytes (67,107,328 to 67,107,863) old** |
| `fork()`, store inside, a middle page | **100 wrong: bytes 19,280 to 23,375 old** | right | 2 right, 98 NOTRUN | NOTRUN |
| `posix_spawn()`, store in the first page | right | right | NOTRUN | NOTRUN |
| `posix_spawn()`, store past the range | right | right | right | right |
| `posix_spawn()`, store inside | right | right | 32 right, 68 NOTRUN | NOTRUN |

- **FUSE, not efs:** the same three cells fail on a file system of some seventy lines with `direct_io`: success, full
  count, no errno, and bytes 0 to 2,895, bytes 43,856 to 47,830 or bytes 19,280 to 23,375 still old. With the page cache
  every cell is right. So what efs replies is not needed for it.
- **NFS 4 with `O_DIRECT` does it too** (`vers=4.2`, `rsize=65536`): `fork()` and one store past the range left the last
  partial page of a successful 64 MiB read old, 100 of 100; the same store without a child, or after `posix_spawn()`:
  100 right each. `nfs.ko` imports `iov_iter_get_pages_alloc2`, not the pinning call. The cells with the first and a
  middle page are NOTRUN on NFS: that data had landed before the store. So this is not particular to FUSE or efs: it is
  direct I/O on this kernel where the pages are not pinned. On NFS the program asks for `O_DIRECT`, which `open(2)`
  warns about; on efs it does not ask, because efs sets direct I/O itself.
- **xfs:** the cell that fails on FUSE and NFS with the last page was right 100 of 100, that page still unfilled at the
  store. Not observable: whether the kernel had already taken its reference on that page when the child was started; a
  reference taken afterwards gives a right result on any kernel. The first-page cells are NOTRUN (data landed first in
  all trials). That xfs pins its pages is inference from `xfs.ko`'s symbols, which include `iov_iter_extract_pages`.

```bash
TRIALS=100 unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u scripts/evidence/k144/fork_other.py /tmp fuse buffered local"
```

For the NFS column: `TRIALS=100 python3 -u scripts/evidence/k144/fork_other.py DIR local`, `DIR` on the NFS mount.
Logs, `fcstor013` and the ORCD shared home, `~/efs-artifacts/k144-20261130/fcstor013/ctl/` (`xfs.log`, `nfs.log`,
`id.txt`; `SHA256SUMS` sha256 `cf04dfe7c1f0ac0c7a122a6881bf8f2d33484d53351bbadc5afb79c3fa3fdacb`).

## The harness change: test processes no longer forked by copy

Branch `claude/k144-harness-spawn`, commit `22f918705` (on wave 170, `21bcc61cf`), `tests/k33_daemons.py` only: `efs-mgmt`, the daemon and mount
starts, `fuser` and `fusermount3` get `close_fds=False` and an absolute program path below Python 3.10, which makes
`subprocess` of 3.9 use `posix_spawn` (3.10 and later use `vfork` by themselves and are unchanged).

**System calls** ([`spawn_strace.py`](../../../scripts/evidence/k144/spawn_strace.py), `fcstor013`, Python 3.9.25, the
`587e15d2c` build with the old `k33_daemons.py` and with that tree's file carrying the change as first written, same
binaries; the commit differs from the measured file in a comment and in what wave 170 changed beside it):

| tree | starts | how |
|---|---|---|
| before (`26c1ba7475...`) | 16 | 16 of 16 `clone` with `CLONE_CHILD_CLEARTID\|CLONE_CHILD_SETTID\|SIGCHLD`: copies (`efsd` 3, `efs-fuse` 2, `efs-mgmt` 7, `fuser` 1, `fusermount3` 3) |
| after (`61ebf9e22d...`) | 19 | 19 of 19 `clone3` with `CLONE_VM\|CLONE_VFORK`: no copy (`efs-mgmt` 10) |
| old, again (`26c1ba7475...`, Nov 30 06:06) | 19 | 19 of 19 copies |
| **the committed file** (`3c2774cb2ac1...`, same time) | 19 | **19 of 19** `clone3` with `CLONE_VM\|CLONE_VFORK` |

**The forking loop** (`K144_SHAPE=6 K144_SHAPE_FORK=1 K144_KEEP_GOING=1`, two E3 loops, no neighbours, 3,600 s, both
trees side by side on `fcstor013`):

| tree | runs | rounds | runs with a wrong read |
|---|---|---|---|
| before (old `k33_daemons.py`) | 33 | 165 | 0 |
| after (the change as first written) | 34 | 170 | 0 |

**This comparison shows nothing about the change:** the unchanged tree did not reproduce either. The earlier rate was
one hit in 15 whole rounds of one such loop, a single event, taken while more loops loaded the host; here two loops
ran per tree, 05:25 to 06:26 EST. The comparison that does show it is below. Both trees' runs ended rc 0.

```bash
python3 scripts/evidence/k144/spawn_strace.py
```

```bash
K144_SHAPE=6 K144_SHAPE_FORK=1 K144_KEEP_GOING=1 NEIGHBOURS= sh scripts/evidence/k144/loop.sh /tmp/k144-out /tmp/k144-run 2 3600
```

(`spawn_strace.py` inside the same `unshare` line as above.) Logs: `~/efs-artifacts/k144-20261130/fcstor013/`
`spawn-before/` and `spawn-after/`, `spawn.SHA256SUMS` sha256 `1e864fe55ea74be125aea6edd8f205c7c5271e0f5f84b8ec8695f7f5b35c336b`.

**The loop that does reproduce it, with and without the change** (`fcstor013`, `587e15d2c` binaries, `MALLOC_ARENA_MAX=1`,
300 s per row, the two trees side by side beside the loops above; `fork_read.py` as of `21bcc61cf`, sha256
`40b6bd035ffe...aea3`, whose first natural row starts its children through the harness's `k.mgmt`):

| tree | children through the harness: reads / children | **wrong reads** | `posix_spawn` row: reads / children | wrong |
|---|---|---|---|---|
| old `k33_daemons.py` (`26c1ba7475...`) | 48,850 / 124,660 | **36,870** | 57,242 / 253,267 | 0 |
| committed (`3c2774cb2ac1...`) | 56,698 / 214,419 | **0** | 58,410 / 253,034 | 0 |

The forced control (explicit `fork()`, first-page store, one trial) was wrong in both trees (bytes 0 to 2,895 old).
The loop exercises the harness's `efs-mgmt` calls beside a read; daemon and mount starts during a read are covered by
the system calls above only. `fork_wide.py` starts its children itself, so the change cannot show there. Binaries:
`efs-fuse` `25fc1a2c7790635bce13283c48f8e1a31242136df470375bdb842494906c6a75`, `efs-mgmt`
`7bf7342be066d542ccfd830ecba2ea76fbbdc20b1034e21639513d95395202fb`, `tests/faults/efsd`
`b7fc2de46c6db163e4dd914a5192e345c7a75fda592d83ea2d603be8b1709859`. Logs: `~/efs-artifacts/k144-20261130/fcstor013/harness-natural/`,
`SHA256SUMS` sha256 `70a70eeea9a9ee7d2b477e1472d6c3b59531364968aea2851df05cef19119979`. From the root of a built tree,
with that `fork_read.py` and the `k33_daemons.py` under test:

```bash
git show 21bcc61cf:scripts/evidence/k144/fork_read.py > scripts/evidence/k144/fork_read.py
```

```bash
MALLOC_ARENA_MAX=1 TRIALS=1 VARIANTS=fork+store-before unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u -B scripts/evidence/k144/fork_read.py 300"
```

`fork_read.py`'s natural loop now starts its children with `subprocess.run` itself, copying the process on every
Python, so that it keeps forking after this change.

**Inherited descriptors** ([`inherited_fds.py`](../../../scripts/evidence/k144/inherited_fds.py), `fcstor013`, GNU
Make 4.3, Python 3.9.25; a `sleep 15` stands for a daemon that outlives its test, started as the harness starts one).
With `close_fds=False` such a process keeps every inheritable descriptor of the test; its output goes to a log, so
descriptors 1 and 2 are never the runner's.

| test run by | the test holds | the left process keeps beyond 0 to 2 | the runner returns after |
|---|---|---|---|
| the python block of `make_test_summary.sh` (the gate) | 0, 1, 2 | nothing | 0.06 s |
| `make -j4`, a plain recipe line | 0, 1, 2 | nothing | 0.06 s |
| `make -j4`, a recursive line (`+` or `$(MAKE)`) | 0 to 4 (3 and 4: the jobserver pipe) | **3 and 4** | **15.04 s: `make` waits until the left process exits** |
| the same, `close_fds=True` (the old harness) | 0 to 4 | nothing | 0.06 s |

The gate's runner starts every command with `close_fds=True`, so nothing above 2 reaches a test, and it waits only on
its own output pipe, which a daemon does not hold. The 13 recursive recipe lines of the Makefile at `40ecc90ff` only
call `$(MAKE)`; the tests of those sub-makes run from plain lines. So, by reading, no gate or `make` target of this tree
can be kept waiting; a new recipe line that runs a daemon test with `+`, or on a line naming `$(MAKE)`, could be. Descriptor 0
(the runner's own input) is inherited as before. Not measured: GNU Make 4.4. Python 3.10 and later are unchanged by
the commit. Run from the root of a tree: `python3 scripts/evidence/k144/inherited_fds.py`.

Limits: Python 3.9's `os.posix_spawn` holds the interpreter lock until the child's `execve()` returns. The full gate
was NOTRUN on the branch by this session.

### What the no-copy start costs

Asked because the gate ran about 1.5 % longer in wave 171 than in wave 170 on both its hosts. `fcstor013`, `de6538f3d`
built there (Nov 30 06:41 EST), Python 3.9.25, host idle (load 0.1 to 0.5);
[`start_cost.py`](../../../scripts/evidence/k144/start_cost.py) (sha256 `27d7aed4aa2a...f20c`), the `k33_daemons.py` of
`21bcc61cf` against the committed one, 20 fresh processes each, alternating.

| | old | new |
|---|---|---|
| `Cluster.start()` call, median | 1.19 ms | 0.28 ms |
| 200 `k.mgmt` calls: median, total | 2.04 ms, 0.41 s | 1.19 ms, 0.24 s |
| the same beside a counting Python thread: median, total | 31.5 ms, 6.33 s | 26.9 ms, 5.81 s |
| that thread's longest pause, median | 0.66 ms | 0.27 ms |
| **20 starts of 3 members to 3 voters: mean, total** | 2.26 s, 45.2 s | **2.70 s, 54.0 s** |
| starts in which a joining member asked the seed before it listened | **0 of 20** | **19 of 20** |

- Every start call and every `mgmt` call is cheaper, so Python 3.9's `posix_spawn` holding the interpreter lock is not
  what costs here.
- The members are started faster than the seed reaches `listen()` (5 to 7 ms after the first start in a traced run of 10
  starts per file). A joining member then logs `join: ... does not answer; retrying` and asks again a second later. New
  file, by the number of joining members that retried (median seconds to 3 voters): none 1.82, one 3.31, two 2.41.
- An earlier run of the same 20 and 20, before the script counted retries: mean 2.29 s against 2.73 s.
- Not established: how much of the gate's difference (17 of 1,010 s) this is; the gate's cluster starts were not counted.

Logs: `~/efs-artifacts/k144-20261130/fcstor013/w171/`: `cost2.log` (sha256
`21e3e57cd70f4eb751306960af88d978c96483d9c5966191c20dc32c58866902`), `cost.log` (`295cb0b264da...be6da`), `phase.log`
(`678051cd2029...5455`, from `phase.py` beside it), `id.txt`. From the root of a built tree:

```bash
git show 21bcc61cf:tests/k33_daemons.py > tests/k33_old.py
```

```bash
unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u -B scripts/evidence/k144/start_cost.py k33_old.py 20"
```

### One whole run traced, and clean rounds of the forking shape

Verdict: **PASS: 655 rounds of the forking shape with the changed harness, no wrong read; one whole traced run of
the same test started 2,223 processes, none a copy of the test.** Both on `fcstor013`, devel `de6538f3d`.

How many rounds could show anything: the old harness had 2 wrong reads in 5,907 rounds of the test: 1 in 5,632 of
the plain test (series 1 to 7), 1 in 180 of the forking shape (15 and 165 rounds), and none in 95 rounds with the extra
mounts and no forking thread. A clean loop is unlikely to be luck at 95 % after about 3 / rate rounds: **about 540**
against the forking shape's rate, about 8,900 against the pooled one. Each rate rests on one or two events (the 95 % range of
"1 in 180" runs from about 1 in 7,000 to 1 in 32). **So the round count alone shows little.** What it stands beside is
the mechanism: no process the test starts copies it (below), and the loop that does reproduce the fault went from
36,870 wrong reads to 0 (above).

| loop | E3 loops, neighbours | runs, rc 0 | rounds | reads by the six fresh mounts | wrong reads |
|---|---|---|---|---|---|
| `K144_SHAPE=6 K144_SHAPE_FORK=1`, 06:51 to 08:17 EST, ended by the stop file | 5, none | 131 of 131 | 655 | 235,800 | **0** |

In POSIX terms: while a second thread of the reading process started `efs-mgmt` in a loop, all 235,800 reads of
acknowledged files through newly mounted clients on the restarted member returned success and the written bytes. The
test's own probe reads: 9,930 of 9,930 right. 920,023 files were acknowledged; member 1 was restarted 171 times
(131 `SIGTERM`, 40 `SIGKILL`). The 540 rounds were passed; the loop ran on to 655.

**The traced run** ([`spawn_strace.py`](../../../scripts/evidence/k144/spawn_strace.py) `check`): one
`e3_capture.py 4` in the forking shape under `strace -f` of `clone`, `clone3`, `fork`, `vfork` and `execve`, ran to
PASS (481 s, 5 rounds, 4,950 acknowledged files). The threads of the test program created 2,223 processes, all with
`CLONE_VM|CLONE_VFORK` (the child borrows the parent's memory until its `execve()`; no page is shared copy-on-write),
**0 copies**; 2,132 `execve` lines of `efs-mgmt`. `strace` changes timing, and this run is not among the loop's. Not
counted: processes the started programs created themselves.

Limits: one host, one el9 kernel, five E3 loops without neighbours (load average 23.5 at 07:09, 22.3 at 08:15, only
this loop's processes above 5 % CPU). The old harness's one hit in this shape came while more loops loaded the host,
and its 165 later rounds in this shape showed nothing either. The rounds are of devel `de6538f3d`, the old hits of
`587e15d2c`. That the first Nov 30 hit and the Nov 19 and Nov 29 sightings are the same fault stays inferred.

Build (Nov 30 06:41 EST; base `6ede10a1e` plus the diff, 2,754 files blob-checked, 10 warnings): `efsd`
`0b711b3aeed2ff8d1fbfe74804087a0874964d75e7b950f19979c9daeba3c779`, `efs-fuse`
`1988217719b15e5ef086888493087c01031e5b33545ca7c5face9a2a3d2eee82`, `efs-mgmt`
`0913b5b1c829f95ded6c6907c0581ebe484a58e63651065ef46b986b585c259f`, `tests/faults/efsd`
`8aa1f3c346137d781a3a6e5c74b427ba6eea2e7c73a6ed4260cec4d9a8ce6f2a`, `tests/k33_daemons.py` `3c2774cb2ac1...`,
Python 3.9.25. From the root of a built tree:

```bash
K144_SHAPE=6 K144_SHAPE_FORK=1 NEIGHBOURS= sh scripts/evidence/k144/loop.sh /tmp/k144-out /tmp/k144-run 5 10800
```

```bash
K144_SHAPE=6 K144_SHAPE_FORK=1 unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec strace -f --seccomp-bpf -e trace=clone,clone3,fork,vfork,execve -o /tmp/e3.strace python3 -u -B scripts/evidence/k144/e3_capture.py 4"
```

```bash
python3 -B scripts/evidence/k144/spawn_strace.py check /tmp/e3.strace
```

Expected: `loop.sh` writes `runs.tsv` with rc 0 and hit 0 on every line (a hit stops the loop and packs the run);
`check` prints 0 copies and exits 0. Touch `/tmp/k144-out/stop` to end the loop. Logs (not in Git),
`fcstor013:~/efs-artifacts/k144-20261130/fcstor013/w171/`: `vloop/` (`SHA256SUMS` sha256 `3583e22b9cc8694b7647d142b1ad2b30671bbcd0d16228b7e2a68f350e032291`), `vstrace.log`
(`3d06507f0f6c6eed4d718694a8ac40141db1a49031c6725885b5cd7c762833dd`), `e3.strace.gz`
(`5c859e5a3b3fcdb4bbf0c88e8ccb215c9fa99a7211add771d039fcbb746f34ba`).

### Proposed K144 row text (the coordinator's to apply)

State VERIFY. "Nov 30: the reading process's own `fork()` explains the second hit; the harness no longer copies the
process (traced run: 2,223 processes, 0 copies) and the loop that reproduced the fault went from 36,870 wrong reads to
0 of 56,698. 655 clean rounds of the forking shape on `fcstor013`, `de6538f3d`; against the old rate in that
shape (1 in 180, one event) that is enough at 95 %, against the pooled rate (2 in 5,907) it is not: the round count
alone shows little. Not shown: that the Nov 19, Nov 29 and first Nov 30 reads were this fault (inferred; no buffer
address kept). The fault itself stays: [K10](../k/K010.md)."

README line: "K144: VERIFY; 655 clean forking-shape rounds and a traced run without a copy of the test process
(measurement: `2026-11/k144-catchup-loop-20261129.md`)."

### Harnesses never isolated from W121

How it was isolated before: [`orcd_qvote/workload.py`](../../../tests/live/orcd_qvote/workload.py) starts its query
processes before any mounted-I/O thread; [`exclusive_create_visibility.py`](../../../tests/live/exclusive_create_visibility.py)
`--spawn` starts its writers with `posix_spawn`; the Stage 2 D3 queries go through `spawn_capture` of
[`stage2_helpers.py`](../../../scripts/stage2_helpers.py)
([Task X](../2026-10/k52-immediate-readback-20261028.md)). With the change above, the tests whose only process starts are
those of `k33_daemons.py` are covered too, E3 among them. By reading of the sources (a scan of `tests/` and `scripts/`
without `scripts/evidence/` for threads that read beside process starts; nothing traced), these start processes of their
own while a thread of the same process reads a mount. The first, the D4 qualification harness, is since changed
([below](#the-d4-harness-changed-the-same-way)); the other two are unchanged:

- [`tests/live/gc_reclamation.py`](../../../tests/live/gc_reclamation.py) with `--replication-pressure` (no gate fixture
  sets it): a thread of `pressure_phases` runs `efs-mgmt raft-status` while the pool workers of
  [`tiny_sustained.py`](../../../tests/live/tiny_sustained.py) read with `read_bytes()`.
- [`tests/live/nfs_publication_stress.py`](../../../tests/live/nfs_publication_stress.py) (workers run `cp` while others
  `read_bytes()`) when its directory is on an efs mount; through an NFS client's page cache it is not exposed.

On purpose, to reproduce it: [`fork_repro.py`](../../../tests/live/orcd_raft_kv/fork_repro.py) `fork`,
[`k52_readback.py`](../../../tests/live/k52_readback.py) `--reader in-process`, and `exclusive_create_visibility.py`
without `--spawn` (`w121_exclusive_fork` of the ORCD live suites).

### The D4 harness changed the same way

Verdict: **PASS: no process start of `scripts/d4_progress.py` copies it; the D4 loopback test passes.** Commit
`d2c79940f`: below Python 3.10 its starts (`efs-mgmt`, `sh`, `ssh`, `.efs/stats`) go through one function with
`close_fds=False` and a program path with a directory; `.efs/stats` no longer gets the mount as working directory (that
alone forces a copy; the command takes its directory from its own path). Before the change, its main thread ran status
calls and its foreground thread started `.efs/stats` while the harness read files back.

`fcstor013`, that commit's tree (base `6ede10a1e` plus the diff, 2,778 files blob-checked, 10 warnings), Python 3.9.25,
`tests/test_d4_progress.py` (three members on loopback, 8 writers, 45 s load, transport left at `auto` and which one
connected not recorded) in its own namespaces, "before" =
the same tree with `scripts/d4_progress.py` of `4e655404b`. Whole test under `strace -f`, one run each:

| harness | processes created by the test program | copies of it | `efs-mgmt` / `sh` / `.efs/stats` starts by copy | `ssh` start (stand-in program, separate run) | test |
|---|---|---|---|---|---|
| before | 365 | **355** | 172 / 99 / 84 | copy | PASS |
| after | 274 | **0** | 0 of 134 / 0 of 75 / 0 of 58 | no copy | PASS |

The counts differ with the loop's timing. The ten starts without a copy in "before" are `k33_daemons.py`'s.

Does the harness still measure the same? Five untraced runs of each, alternating, 10 of 10 PASS, no foreground error or
overdue operation, no bad file; medians over the five runs:

| harness | foreground operations | files verified | median latency: `write`+`fsync` 1 MiB / `read` 1 MiB / `.efs/stats` | largest latency: the same three |
|---|---|---|---|---|
| before | 519 (431 to 561) | 20,847 | 68 / 46 / 60 ms | 283 / 128 / 133 ms |
| after | 511 (421 to 521) | 20,748 | 67 / 48 / 56 ms | 310 / 124 / 254 ms |

The per-run largest `.efs/stats` latency was higher after in the median (ranges overlap: 88 to 238 ms before, 172 to
293 ms after; bound 10 s); five runs do not settle whether the change causes it, and it was not examined. The traced pair ran fewer foreground
operations after (117 against 175); the untraced runs do not show that. Not run: a real two-host D4 (`ssh` was a
stand-in), Python 3.10 or later (unchanged by the commit).

From the root of a built tree; each measurement once per harness file, the "before" file put in place with:

```bash
git show 4e655404b:scripts/d4_progress.py > scripts/d4_progress.py
```

The traced run, then its count (`check` prints the copies and exits 0 only when there are none):

```bash
unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec strace -f --seccomp-bpf -e trace=clone,clone3,fork,vfork,execve -o /tmp/d4.strace python3 -u -B tests/test_d4_progress.py"
```

```bash
python3 -B scripts/evidence/k144/spawn_strace.py check /tmp/d4.strace
```

One untraced run (five per file, alternating); the table reads `measured` of `d4-result.json` in the named directory:

```bash
EFS_D4_ARTIFACTS=/tmp/d4-out unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u -B tests/test_d4_progress.py"
```

The `ssh` start, with a program named `ssh` that prints `42` first in `PATH` (`/tmp/stub/ssh`), then `check` on its trace:

```bash
PATH=/tmp/stub:$PATH strace -f -e trace=clone,clone3,fork,vfork,execve -o /tmp/ssh.strace python3 -B -c 'import sys; sys.path.insert(0, "scripts"); import d4_progress as d; print(d.Access("/bin/true", "x", {1: "stubhost"}).server_rss(1, "127.0.0.1:1"))'
```

Binaries: `efsd`
`0d43e6854c202e0003938af8eeedd1d383b4757dbb68e49eb702c33388c5ba4f`, `efs-fuse`
`f8d502b700c4c96936dbcaabf11386c87a4e4780c2f375a908f0f376a01130e3`, `efs-mgmt`
`7c45006bead55e4bf41021e3b7e8f9fafa86bc3be44ea8bfa3761e7b9809c0c9`, `tests/faults/efsd`
`a51583ee0647d1f19a2cff1bbd2f68a020ba5d17c92080133de6bc4dd2b349ba`. Logs (not in Git):
`fcstor013:~/efs-artifacts/k144-20261130/fcstor013/d4/` (traces, per-run results `ab/`, `id.txt`, run scripts;
`SHA256SUMS` sha256 `0c3d16e21a2783b371b57e54d7ca44058bef51c5eb9e92443ac9ace1658a4489`).

## The sighting, in POSIX terms

From the gate log on `587e15d2c` (`fcstor007`, 8-job gate;
`~/efs-artifacts/gate-budget-release-20261129/dev/gate-3/fail-853.log`, sha256
`24c9e15427bef25eff0c3a8ad4376de5df61a8978237e485c8e037fb7b12b412`):

- Call: open and `read()` of a whole acknowledged file (`r2/w2-00000`, 47,831 bytes) through a new mount on member 1,
  after a `SIGTERM` restart (4 members, round 2), 0.46 s on the test's clock, which starts when the restart call
  returns.
- Returned: success, 47,831 bytes, different from the written bytes from offset 0, not zeros there. No errno.
- Expected: the written bytes. A wait, or an error such as `EIO`, `EAGAIN` or `ETIMEDOUT`, would also keep the
  invariant.
- A second read of the file, made right afterwards, returned the right bytes (`again=None`).
- The file existed before the stop (by reading of the harness): the probe reads the ten newest acknowledged names and
  the first five, `r2/w2-00000` is the first file of writer 2, and the member is stopped only after five files are
  acknowledged. So this was wrong bytes for a file acknowledged before the restart, not for one written while the
  member was down.
- Raft indices, sampled **after** the wrong read: member 1, group 0, applied 17,417 and commit 17,417; the leader's
  commit 17,449. Member 1 hosts group 0 only.

The log does not hold the returned bytes, and the stores were deleted.

## Series

[`loop.sh`](../../../scripts/evidence/k144/loop.sh): loops of
[`e3_capture.py`](../../../scripts/evidence/k144/e3_capture.py) `4` (that is, `tests/test_e3_catchup.py 4`, five rounds
per run; five loops in series 1 and 2, one in series 3 to 5) beside one loop each of the six tests that ran during the
failing gate's window (`test_k185_read_truncate`, `test_stop_blocked_stderr`, `test_pump_logging`, `test_d4_progress`,
`test_k33_bookkeeping`, `test_w159_apply_wait`).
The first wrong read would stop all loops and keep that run's stores and logs.

A restart of member 1 (the member outside group 2, the shape that failed) happens in round 2 (`SIGTERM`) of every run,
and in some round-5 `SIGKILL` restarts.

| series | host, E3 loops | tree | runs, rc 0 | rounds | restarts of member 1 (`SIGTERM` / `SIGKILL`) | wrong reads | neighbour runs, rc 0 |
|---|---|---|---|---|---|---|---|
| 1 | `fcstor010`, 5 | devel `0908af396` | 201 of 201 | 1,005 | 201 / 62 | 0 | 546 of 546 |
| 2 | `fcstor010`, 5 | `587e15d2c`, the tree that failed | 218 of 218 | 1,090 | 218 / 88 | 0 | 604 of 604 |
| 3 | `fcstor010`, 1 | `587e15d2c` | 66 of 66 | 330 | 66 / 25 | 0 | 1,481 of 1,481 |
| 4 | `fcstor013`, 1 | `587e15d2c` | 67 of 67 | 335 | 67 / 29 | 0 | 1,483 of 1,483 |
| 5 | `amd`, 1 | `587e15d2c` | 111 of 111 | 555 | 111 / 32 | 0 | 1,404 of 1,414 |
| 6 | `fcstor013`, 5 | `587e15d2c` | 285 of 286 | 1,427 | 286 / 108 | **1** | 782 of 782 |

- Series 1 ran 69 minutes (18:47 to 19:56 EST) and was stopped by hand with the stop file; runs in flight finished.
  A run took 86 to 133 s. 469,156 files were acknowledged; no probe read was counted bad.
- Series 2 ran 77 minutes (19:57 to 21:14 EST) until its time limit. A run took 88 to 151 s. 508,998 files were
  acknowledged; no probe read was counted bad.
- Series 3 to 5 ran side by side for three hours (21:40 to 00:41 EST) until their time limit, with the same parameters.
  One E3 loop per host raised the files per round at the cost of rounds: about 400 rounds an hour on the three hosts
  together, against about 850 an hour on one host in series 1 and 2. Short runs before them to choose the number of E3
  loops (13 runs, 65 rounds) had no wrong read either; they are not in the table.
- Series 6 ran 98 minutes from 01:43 EST until its hit stopped it (the loop starts no run after a hit). The capture was
  replaced at 02:09:29 EST by one that compares the returned bytes with every file of the run in whole blocks; it found
  none for this hit. The search for a stretch of another file
  ([`classify.py`](../../../scripts/evidence/k144/classify.py), "spans") was added after the hit and run on the kept
  bytes.
- Both trees: `tests/test_e3_catchup.py` and `tests/k33_daemons.py` are the same. Product code differs: from
  `587e15d2c` to `0908af396` come the K205 forward and RDMA cut changes, a batch of efficiency changes (one makes the
  retirement of queued ReadIndex requests linear, `22648521b`) and the K206 client fix. So series 1 alone says little
  about the failing tree.
- Capture check: with `K144_FORCE=1` one byte of the first compared read is flipped; the run then failed and wrote the
  bytes and the JSON (stat on each mount, second read, other mounts, `raft-status` of every member, differing ranges).
  Run on `fcstor010` only, not repeated in the port mode.

## Write rate against the failing run

Files acknowledged per round (`acked`, and `acked_while_down` while the victim was stopped), from the round lines:

| run | rounds counted | `acked` median (min to max) | `acked_while_down` median (min to max) | catch-up, s, median |
|---|---|---|---|---|
| failing gate, round 1 (round 2 printed no line) | 1 | 2,442 | 1,481 | 0.28 |
| series 1, all rounds | 1,005 | 428 (174 to 1,250) | 239 (65 to 1,072) | 0.43 |
| series 1, round 2 | 201 | 401 (205 to 1,140) | 224 (107 to 948) | 0.40 |
| series 2, all rounds | 1,090 | 411 (180 to 2,627) | 233 (57 to 1,691) | 0.43 |
| series 2, round 2 | 218 | 386 (233 to 1,530) | 222 (105 to 997) | 0.40 |
| series 3, all rounds | 330 | 1,338 (569 to 2,221) | 721 (253 to 1,578) | 0.46 |
| series 4, all rounds | 335 | 1,284 (561 to 2,465) | 708 (258 to 1,630) | 0.46 |
| series 5, all rounds | 555 | 670 (282 to 1,657) | 383 (104 to 1,017) | 0.43 |
| series 6, rounds that finished | 1,427 | 427 (200 to 1,553) | 244 (50 to 1,071) | 0.42 |

Rounds with 2,000 acknowledged files or more: 3 in series 1 and 2, 8 in series 3, 20 in series 4, none in series 5 or
6. So the returning member usually had less to catch up on, with fewer writes arriving, than in the Nov 29 failing run.
In the rounds that finished the probe made 83,940 reads, every one right and none transient (the round of the hit
printed no count).

## Neighbour tests that failed (series 5, `amd` only)

None of the 4,896 neighbour runs on the two `fcstor` hosts failed (series 3, 4 and 6 ran the same tree as `amd`). On
`amd`, 10 of 1,414 did. That host differs in its system, Python, compiler, libfuse, store disk and in the port mode on a
shared loopback (below); which of these matters, if any, was not examined. Each failed run's log is kept as
`run1/n-<test>-fail-<run>.log`.

| test | failed | what it reported |
|---|---|---|
| `test_w159_apply_wait` | 8 of 199 | nonzero `wait_timeouts_own` where 0 is required: a member answered BUSY after waiting for its own committed entry. The creates and unlinks themselves returned success |
| `test_stop_blocked_stderr` | 1 of 339 | an `efsd` had not exited 55 s after `SIGTERM` with its stderr pipe full |
| `test_pump_logging` | 1 of 121 | `data ops served but no iostats line` (2 against 4) |

## Whose bytes the old sightings returned (Nov 30)

**NOTRUN for all four sightings: no returned bytes were kept.** Asked: compare what each wrong `read()` returned with
every file of its run, to tell another file's content from stale, zero or unknown bytes. Looked on the ORCD shared home
(`sha256sum -c` of the Nov 19 `SHA256SUMS` passed) and listed the failing runs' work directories on `fstor007`: gone.

| sighting | file read | kept of the returned bytes | probe mount's log | writer mount's log |
|---|---|---|---|---|
| Nov 19, 3 members | `r1/w1-00651` | the word `mismatch` | 0 `inode-rpc: retry`, 0 `why=recv` | retries, no `why=recv` |
| Nov 19, 3 members | `r1/w1-00000` | the word `mismatch` | 0 and 0 | one `why=recv` (`type=47 rc=-6 nid=3`), 5.2 s before the probe mount started |
| Nov 19, 5 members | `r1/w0-00001` | the word `mismatch` | 0 and 0 | retries, no `why=recv` |
| Nov 29, 4 members | `r2/w2-00000` | length 47,831 (the full size), first difference at offset 0, not zeros there, second read right | not kept | not kept |

- Nov 19: `~/efs-artifacts/e3c-20261119/`: `first/run-{3-2,3-3,5-2}.log` and, under `mismatch-dirs/`, daemon and mount
  logs only. The harness of that day did not record length or offset.
- Nov 29: `fail-853.log` (above) holds the line quoted and no bytes.
- The inode number the probe mount saw, against the other mounts, was recorded in no sighting.

**From now on** a hit names the bytes: [`classify.py`](../../../scripts/evidence/k144/classify.py), run by
`e3_capture.py` for the first five hits of a run, compares the returned bytes with every name a writer set out to write
in the run: equal to a file, the start of a longer one, a shorter one padded with zeros, the XOR of two, per 128 KiB
block a block of a file at offset 0, 128 KiB or 256 KiB, and, from each place where the bytes depart from the written
ones, how far they equal a stretch of another file; and says how many reads ago the same mount read that name. The
capture also records whether the inode numbers differ between mounts and every mount's `inode-rpc: retry` lines. The
first version (all but the last comparison) was checked on `fcstor013`: `K144_FORCE=other`, which answers a read with
the file read before it, was reported as equal to that file, read 1 read before; `K144_FORCE=1` (one byte flipped) as no
file. `classify.py` run alone checks each comparison on made-up files; given the `1.json` of a hit it classifies the
`1.got` beside it.

## Environment and reproduction

- No host is the gate's `fcstor007` (96 CPUs). `fcstor010` and `fcstor013`: 24 cores, gcc 11.5.0, Python 3.9.25,
  private copy of libfuse, stores under `/tmp` (`/dev/md0`), every loop in its own user, network, mount and pid
  namespace.
  `amd`: 32 CPUs, Ubuntu, gcc 15.2.0, Python 3.14.4, system libfuse 3.18.2, stores under `$HOME` (NVMe, ext4). It
  refuses unprivileged user namespaces, so no namespaces there: the host's loopback, 12 ports per loop in 18600 to 18699
  through [`gate_ports.py`](../../../scripts/evidence/k185/gate_ports.py); a sampler saw no daemon listener outside them.
- TCP on loopback (the E3 test sets it), buffered I/O, the harness's store quota.
- Load average: series 1 and 2 about 35 to 48. Series 3 to 5, 1-minute average sampled ten minutes in: 24.2
  (`fcstor010`), 27.5 (`fcstor013`), 29.5 (`amd`); 15-minute average at the end: 26.5, 25.5, 29.2.
- The [K207 series](k207-late-flush-20261129.md) and two builds ran on the host during part of series 1 (about 18:59 to
  19:10), and one build during its later part.
- Builds: base `6ede10a1e` plus the diff to the commit, blob hashes of `src`, `include`, `tests` and `Makefile`
  checked, `make all test-bins tests/faults/efsd`, exit 0, 10 warnings.

| binary | `0908af396` | `587e15d2c` |
|---|---|---|
| `efsd` | `809d219e5a662681025eb7a869eea3a4fc803c230e99c8cc63cd215609292c92` | `f6456ce49ef7014fb47494d7811a582361af9975bc590812cf712ceb3080f54e` |
| `efs-fuse` | `e478a36463f28010f9f17ccca57bbcfb2a29b22619ecfffbb7896bb343408b67` | `337196e66fe01aaa4386a93babca0f38e063c560833fd603e908e2a92b798e6b` |
| `efs-mgmt` | `053189e71b68da0a015ee44db1a771f3cb3964c89804e39476985224f6876e59` | `816d34bca2684f307929d1d83f5e52064377f40f8d9779eb680955e00a4a521b` |
| `tests/faults/efsd` | `2f3a1384cfee1527017855ae9edfbd9e2ebe9487cf516b8162c812b1e6b4e752` | `c85cf378f2e207241d5f13ef4affd58a830d3c84a62e85e35a1c8aefbe77d982` |

Series 3 to 5 were built the same way (`587e15d2c`; on `amd` from `git archive`, the same blob check, 19 warnings):

| binary | `fcstor010` | `fcstor013` | `amd` |
|---|---|---|---|
| `efsd` | `0c6fc2985cc742971d8d158f8da04a5592b0d5230bb0b0f0cc58c016fc25dd5f` | `208c26f7870b79d828d15e5a89154b24a36ccba39cfbd7252ef12438d4ef72d9` | `e0fbd1bdb7ae20d469d3e5f97f917c6737cce5ea498c5895d9ac2fc33ef2711b` |
| `efs-fuse` | `3dbb7c57084cc22452b21e7a875f480b25d3644e4641e0a27e42db606527bedc` | `7bbc9a689cc808080b74a1a6167ccc07d1db7fb26f448bd9c6016567ca053580` | `ef8598e18455b182c25d959c9e28f7b6f254ddb5fd77894290921b9c7c9a5a13` |
| `efs-mgmt` | `6e2e50089eab09d1ff1db77857b17b259f9fc556b5acf79beed2f9f353b0886f` | `49647c38c1473aa062a20d149cd596d3ad184f864f9202c068e74384c10e9a70` | `3476f0cc4a047ea328dbf2574f893df7703ccab432ad74d24e57e15999d227cd` |
| `tests/faults/efsd` | `d381a15fbf6f0491185b4df8ffea2f5272f8295f0705e37510cdb7244317c4a2` | `1b62eaa62388afe4d4b4fd6c7a90a59f45ac386aa099bbfa5c18406cd3571ad0` | `87949dbfdfd5bbbf31d300efd6b8bc0b8ce791e5aba1431ba944ac77142df711` |

Series 6 ran on `fcstor013` on a rebuild of `587e15d2c` (Nov 30 01:42 EST; the series 4 tree had been deleted;
same method, 1,514 files checked with 0 differences, 10 warnings), so its hashes differ from the column above:
`efsd` `ab5fd0dfe1e6e50659a8c224eae78a433350a97a72396508c28c10d968d323d8`,
`efs-fuse` `25fc1a2c7790635bce13283c48f8e1a31242136df470375bdb842494906c6a75`,
`efs-mgmt` `7bf7342be066d542ccfd830ecba2ea76fbbdc20b1034e21639513d95395202fb`,
`tests/faults/efsd` `b7fc2de46c6db163e4dd914a5192e345c7a75fda592d83ea2d603be8b1709859`.

Further loops of Nov 30 on `fcstor013` (not in the tables above), all ended by 04:32 EST:

| loop | E3 loops, neighbours | runs | rounds | wrong reads |
|---|---|---|---|---|
| series 7: series 6's parameters, new directory, from 03:35 | 5, six | 178 | 890 | 0 (453 of 453 neighbour runs rc 0) |
| `K144_SHAPE=6`, probe mounts under `strace`, from 04:00 | 1, none | 11 | 55 | 0 |
| `K144_SHAPE=6`, probe mounts on a sanitizer build, from 04:00 | 1, none | 8 | 40 | 0, no sanitizer report |
| `K144_SHAPE=6 K144_SHAPE_FORK=1`, from 04:21 | 1, none | 4 | 15 whole | 1, in run 4 (the second hit) |

`K144_SHAPE=6` adds after every restart six fresh mounts on the restarted member reading files two at a time, each pair
twice (runs 1 to 4 of the two 04:00 loops the newest 20 and first 10 acknowledged files, later runs and the forking loop
the first 6 three times over and the newest 12). These extra mounts read on the test's main thread, during which the test
starts no process unless `K144_SHAPE_FORK=1` adds a thread running `raft-status`. The two 04:00 loops set
`K144_PROBE_FUSE` for those mounts and the test's probe mount to
[`strace-fuse.sh`](../../../scripts/evidence/k144/strace-fuse.sh) (records every FUSE request and reply and every socket
receive with its count) or to an AddressSanitizer build of the same tree's `efs-fuse` (`make CC=WRAPPER efs-fuse`, the
wrapper adding `-fsanitize=address -march=x86-64-v3 -fno-omit-frame-pointer` to `gcc`; sha256
`8967897c097b743a3d41e4ebc9d0689c95b709c2b0ff0943a69cb003ab1d11f7`; `ASAN_OPTIONS=detect_leaks=0`; a sanitizer in
`efs-fuse` cannot see a fault in the reading process's memory). One full run of each of the two passed first. Tracing and
the sanitizer change timing.

```bash
K144_SHAPE=6 K144_PROBE_FUSE=$PWD/scripts/evidence/k144/strace-fuse.sh NEIGHBOURS= sh scripts/evidence/k144/loop.sh /tmp/k144-out-strace /tmp/k144-run-strace 1 43200
```

From the root of a built tree (for series 2 to 6, copy `scripts/evidence/k144/` into the `587e15d2c` tree, and for the
port mode `scripts/evidence/k185/gate_ports.py`):

```bash
make -j8 all test-bins tests/faults/efsd tests/faults/mapttl-client
sh scripts/evidence/k144/loop.sh /tmp/k144-out /tmp/k144-run 5 4500
```

Series 6 used `5 43200` on its own build (below). `python3 scripts/evidence/k144/classify.py HITDIR/1.json` repeats
the identification of a kept hit. Series 3 to 5 use `1 10800` in place of `5 4500`; on a host without user namespaces,
set `PORTS=18600-18699`. In that mode nothing kills what a timed-out test leaves behind: look for its daemons and mounts
afterwards. [`summary.py`](../../../scripts/evidence/k144/summary.py) `/tmp/k144-out` prints the counts and rates of
these tables.

`runs.tsv` in the output directory holds one line per run; a hit leaves `stop` and `hit-*.tar.gz`. Delete the run
directory afterwards.

Logs of series 1 and 2: `fcstor010:~/efs-artifacts/k144-20261129b/` (`series1/`, `series2/`, `series*.summary`,
`sum.py`, `SHA256SUMS`, sha256 `06f03c61553bb235de86ed2a957968e11deaf731beede4e23f9f62fc338f4746`). Series 3 to 5, in a
directory per host with `run1/`, `run1.summary` and `SHA256SUMS`:

| host | directory | sha256 of `SHA256SUMS` |
|---|---|---|
| `fcstor010` | `~/efs-artifacts/k144-20261129c/fcstor010/` | `7f46ec8b3accda6c42e5a3f9d7f76503764441ef2a38df1b3eb9ff15b0d955f1` |
| `fcstor013` | `~/efs-artifacts/k144-20261129c/fcstor013/` | `c1e1d67beb0fea341ec21afecd7e278d32be5922409c4f4a080080ae2601464d` |
| `amd` | `~/efs-artifacts/k144-20261129c/amd/` | `7ece2c5a7684fced09db762c0b9a5b31780310874833f3ccb634412864dfe1fa` |

**Kept until K144 is VERIFIED** (the archives; the work directory is [pruned](#the-second-hit-nov-30-the-buffers-page-and-a-fork)), `fcstor013` and the ORCD shared home, directory
`~/efs-artifacts/k144-20261130/fcstor013/vol1/`: `hit-1-55.tar.gz` (the run's whole work directory: four stores, member
and mount logs; 406 MB, sha256 `f66937bb5cb10e73c9ed5df0c4610abee028f0c9caa0ec730afd891e15797edf`),
`hit-1-55-capture/` (`1.got` sha256 `568c0fd4d7abac649013bc72d4734cb624f7bf5562d887cf488f1da098be5392`, `1.json`
`79db18ffb7aed7c275c3db36e1132fe004276db9f71b4a753e1d07a2f6d9b1dd`, `classify.out`), `e3-1-55.log`, `runs.tsv`.

## Limits

- The hosts, their CPU counts and the load differ from the failing gate, which ran 8 jobs on 96 CPUs. One E3 loop
  beside the six neighbours, the tests of the failing window, still wrote a median of 27 to 55 % of the failing run's
  files per round. Loops without neighbours ran later (the 04:00 and forking loops; the
  [655 rounds](#one-whole-run-traced-and-clean-rounds-of-the-forking-shape)).
- One hit in 4,742 rounds of series 1 to 6 gives no usable rate and says nothing about a difference between hosts or
  trees; devel `0908af396` was run for 1,005 rounds only (series 1).
- No tracing or status sampling ran beside the test, so member 1's applied and commit indices at the probe reads of
  these runs are not known; only the file counts and catch-up times above.
- A second series with the member's read-path tracing was not run: without a hit rate it would only change the timing.
