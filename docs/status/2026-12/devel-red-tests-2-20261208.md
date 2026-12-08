# Three tests red in test-long on devel (Dec 8 2026)

Purpose: K152 (set back to OPEN) and the two stop tests noted on K042. Verdict: causes found, fixes on `claude/devel-red-tests-2`, tests and fixture only; VERIFY and landing owed to the coordinator. No product source, limit or timeout changed.

Tested: base devel `97033c0c8`, head `d2d9f1ef4`. Hosts: amd (gcc 15.2, logged-in desktop), nuc (gcc 14.4, no desktop daemons); three local members per test cluster, FUSE, `TMPDIR` on the home disk.

## K152: `test_k152_double_stale` ("no third REPORT")

A stale test, on every host. Since `7b83135ee` (D86) the `fsync()` that ends because the members refused the same records twice drops those records (`report-refused-discard` in the mount log). In POSIX terms: the first `fsync()` returns -1 `EIO`, a second returns 0, and the file reads as stored. The test still expected the second `fsync()` to publish the kept records. The commit updated the K190 tests, not this one. The test now checks the discard, an empty file on both mounts, and that writing the same bytes again publishes with exactly 8 chunk rows and nothing left over.

K152's register line "keeps its records, and the next fsync publishes them" is replaced by D86; the row is the coordinator's.

## `test_stop_progress`, `test_k42_peer_stop_open` (`fusermount3 -u`: busy)

amd host behaviour. `gvfs-udisks2-volume-monitor` calls `opendir()`/`readdir()` on the root of every mount it shows to the desktop user; while it holds the directory, `umount` returns `EBUSY`, as for any file system. Evidence: the mount's FUSE log shows its pid looping on the root up to the failed unmount. Both tests passed 3 of 3 on nuc. The fixture now mounts under a dot directory (`<cluster>/.m/<name>`), which GLib does not show; `fsname=none` stays for `gvfsd-trash`, and the dot directory replaces `.trackerignore` for the indexer.

## Results

| Test | devel | head |
| --- | --- | --- |
| `test_k152_double_stale` | nuc 3 of 3 FAIL, amd 3 of 3 FAIL | nuc 10 of 10 PASS; amd 5 of 5 PASS |
| `test_stop_progress` | amd 2 of 3 FAIL (5 of 5 earlier at `24f03f0a5`); nuc 3 of 3 PASS | amd 10 of 10 PASS, then 5 of 5 PASS |
| `test_k42_peer_stop_open` | amd 1 of 3 FAIL; nuc 3 of 3 PASS | amd 10 of 10 PASS, then 5 of 5 PASS |

## Suites on amd

- `make -i test`: one ignored error on each side. devel: `test_b6_room_claimant` (known intermittent). head: `test_k171_progress`, "stepped harness hung". That harness starts no daemon and imports neither changed file; alone it hung 1 of 10 on head and 0 of 10, then at run 23, on devel. It is a rare hang on devel, not looked into.
- `make -i test-long` on head: no failure (no devel run to compare).
- K122 late-live, eight at once, four rounds, on this fixture: 32 of 32 PASS.
- Python 3.9 `py_compile` of both changed files PASS (fcstor005).

Store location: every daemon run here kept its stores under `TMPDIR` in the test user's home directory (`~/devred2/tmp`). All of them started before the rule in `AGENTS.md` at `75dcd8c9c`; a rerun belongs on `/data1`.

## Reproduction

`make -j16`, then run the three tests by name, for example:

```bash
python3 tests/test_k152_double_stale.py
```

`TMPDIR` holds the daemon stores, so it belongs on the host's data volume (`AGENTS.md`); remove it afterwards. The two unmount failures needed a GNOME session of the test's user and mounts under its home directory; outside it GLib's rules show no such mount, so they are not expected to reproduce there (not tested).

## Limits

- Tests that mount without `k33_daemons` (`test_k48_readdir`, `test_k157_stop_lock`) still mount where the desktop sees them.
