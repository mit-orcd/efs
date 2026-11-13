# K131: open after a peer replaces a name (Nov 13)

- **Purpose / gate:** K131, alpha namespace atomicity. **Verdict: NOTRUN** for a new live reproduction or fix. The Nov 12 devel observation remains the baseline: 424–435 `open()` ENOENT responses in 1,000 peer replacements, with zero on one mount. This page records why the proposed client-only name retry is not safe with the current low-level FUSE interface.
- **Source / build:** inspected pinned devel `eeadf00d3` in branch `codex/k131-rename-open-20261113`; no changed binary and no source fix. Local `cc` builds used by the two listed Python unit drivers passed. No cluster binary was built or run.
- **Environment:** local Darwin workspace, no FUSE (`k33_daemons.fuse_ok() == False`); no cluster, transport, I/O mode or fixture. The live reproducer requires three loopback TCP members, two mounts, 4 KiB tagged files, and 1,000 replacements. Shared remote hosts were not used while other gates occupied them.

## Source finding

`ll_open_run` in `src/client/efs_fuse/ll_run.c` receives only `ino` and `fi`. A low-level FUSE `OPEN` request does not carry the parent/name used by the caller. `efs_fuse_open_ino_run` in `open.c` then refreshes that inode and acquires a FileID/lease; if the peer's replacement already removed it, `efs_client_rpc_getchunks_fileid` returns `NOT_FOUND` and the callback returns ENOENT. `lookup.c` has the name during LOOKUP, but an inode may be reached through several hard links or renamed aliases. Retrying one remembered alias during OPEN can silently open a different file from the name the caller used. Changing only `fi->fh` would also leave the kernel's dentry/nodeid at the old inode; `getattr.c` explicitly documents that Linux can omit `fi` for fstat.

The metadata apply path in `src/meta/meta_apply/namespace.c` deletes a last-link inode immediately when there is no lease. The OPEN lease is acquired later. This interval is the lifetime gap. Repair needs a namespace/lease protocol that retains the inode selected by LOOKUP until OPEN can pin it, or an equivalent authoritative by-name open operation with the actual caller name. The current callback cannot supply that name. The relevant server lifetime path includes `src/server/raft_host.c`, which is owned by concurrent K128/K132 work and excluded from this branch. The raced descriptor symptom also requires a real lease/lifetime repair; a name-only retry cannot prove it.

## Reproduction and checks

From the pinned source tree on a host with FUSE, after building its binaries, run `python3 scripts/evidence/k126/rename_open.py` and `python3 scripts/evidence/k126/append_replaced.py`. The first must report `enoent=0`, no other open/read errors and no bad content. The second must report zero raced write/fsync/close failures and keep pre-existing open descriptors usable after rename or unlink. The scripts create a temporary tree under `TMPDIR`, stop their owned daemons, and remove it unless `K126_KEEP` is set. Give each run a bounded deadline and preserve its raw output outside Git.

Local commands on `eeadf00d3`:

```text
python3 scripts/evidence/k126/rename_open.py       # NOTRUN: needs FUSE
python3 scripts/evidence/k126/append_replaced.py   # NOTRUN: needs FUSE
python3 tests/test_attribute_authority_errno.py    # PASS
python3 tests/test_fuse_open_reply.py               # PASS
```

No raw run artifacts were produced. The deterministic checks confirm existing OPEN errno and reply cleanup behavior; they do not exercise peer replacement. Remaining gates: a safe lifetime design across FUSE lookup and server reclaim, a regression failing before and passing after that change, and live two-mount TCP proof within an allocated host window. This page does not change K131's OPEN verdict.
