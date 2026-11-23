# Stage 2 harness changes H1, H3 and H5 (Task S2, Nov 23)

**Verdict: PASS for the three harness changes** (driver test, plan check and five real `identity` runs, after the review fixes); no Stage 2 item, K row, checklist mark or ledger row changes because of it. Related: [run map](stage2-run-map-20261122.md) (items A1, A5, D5; section "Harness changes").

- **Purpose:** the Stage 2 harness changes of the run map that need no user answer. No product code changed.
- **Tested source:** branch `claude/s2-stage2-harness-228835`, head `583da43b77bc493057302760b7018e8f79dbec59` (changes `scripts/qualify.py`, `scripts/qualify_matrix.json`, `tests/test_qualify_driver.py`; later commits only add this page and the graph).

## What changed

| Id | Change | Item |
| --- | --- | --- |
| H5 | Matrix item D5 lists `once` (the gate runs in `loopback-3`, skipped at 6 and 9); the five `disks` notes and the D5 note say what is recorded and where it runs | D5, A5 |
| H3 | Every gate's `result.json` has `host_env`, the start-of-run figure for the driver's work directory: mount point, filesystem type, mount options, free and total bytes; with `--rdma-dev` also the device's presence, GUID and firmware. An unreadable value is recorded as "unavailable", never aborts the run | A5 |
| H1 | `identity` compares the commit token of the binaries' describe string with `--candidate` and records sha256 per host (see below); a selected `ao-readdir` or `soak` with no `tests/faults/efsd` ends the run before any cluster starts, with one message and a `_preflight` FAIL record | A1, C4, E4 |

**Identity verdicts.** PASS needs all of: a readable build id with git metadata (otherwise NOTRUN, as before); a well-formed `--candidate` of 9 to 40 lowercase hex digits (absent: NOTRUN "no frozen --candidate"; malformed, for example `CANDIDATE` or uppercase: FAIL); the describe token before ` (branch` not `-dirty` (FAIL) and carrying a commit of 9 or more digits that is a prefix of the candidate or has the candidate as its prefix (a describe abbreviates, so one side is always the shorter; anything else FAIL); sha256 of `efsd`, `efs-fuse`, `efs-mgmt` on every harness host, and of `tests/faults/efsd` when a fault gate is selected (a missing one: NOTRUN "no sha256 for HOST:FILE"). The end-of-run identity read fails the run when any hash changed since the start. Branch names, tags and dates in the key are not compared. A describe with no commit token, such as an exact-tag build (`v1.0`, no `-g<hash>`), is a FAIL (fail closed); build the candidate with `EFS_GIT_DESCRIBE=<9 digits>-cand` as the freeze procedure says. The fault efsd hash is required on the private host only (where the live harnesses and the preflight look), not on every harness host. A JSON number as `candidate` is refused (FAIL), not an error.

## Runs (second round, head `583da43b77bc493057302760b7018e8f79dbec59`)

node9900 (RHEL 9, Python 3.9.25, xfs), three members over TCP loopback, ports 21140 and 21100. Source: gzipped `git archive` of the head, no wave gate running (`ps` showed no `make_test_summary`, `sanitizer_check` or `efs-merge`). Build: `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<head> EFS_GIT_DESCRIBE=... EFS_GIT_BRANCH=...` rc 0 per variant. `uptime` load average 0.91, 0.59, 0.35 before and 3.96, 1.62, 0.72 after. Raw: node9900 `~/efs-artifacts/s2-20261123-r2/` (`SHA256SUMS` sha256 `e959293ea4245d1c6525770b14e107e50ba08275421627028d2651b07af19d5c`); trees deleted.

| Run | Build under test | Exit | Result |
| --- | --- | ---: | --- |
| `python3 tests/test_qualify_driver.py` | head | 0 | PASS |
| `py_compile` of the test, Python 3.9 | head | 0 | PASS |
| plan check | head | 0 | 26 items, 5 topologies OK |
| `identity`, right `--candidate` (the head) | describe `583da43b7-cand` | 0 | PASS |
| `identity`, wrong `--candidate` (`0123456789ab...`) | same | 1 | FAIL, does not carry the commit |
| `identity`, dirty build | describe `583da43b7-dirty` | 1 | FAIL, dirty build |
| `identity`, branch-named build | describe `0123abcde-cand`, branch named like the candidate | 1 | FAIL, does not carry the commit |
| `identity`, unreadable `efs-mgmt` hash (`chmod 111`) | right build | 3 | NOTRUN, no sha256 for local:efs-mgmt |

The command of each identity run is `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate C --work W --out O --gates identity --port-base 21140 --private-port-base 21100`.
The first round (head `c99502431`, before the review fixes) gave the same right and wrong results and is superseded.

## Mutants (each killed by `tests/test_qualify_driver.py`)

- Missing sha256 not refused (`if absent:` → `if False:`) → the missing-hash cases fail.
- Start and end hash compare removed → the changed-hash case fails.
- Absent candidate returns no verdict → the NOTRUN case fails.
- Compare against the whole key instead of the describe token → the branch-named case fails.
- `-dirty` check removed → the dirty case fails.
- Preflight disabled (returns at once) → the missing-fault-tree test and the CLI exit-1 test fail.
- `host_env` dropped from the gate record → `KeyError: 'host_env'`.
- D5 listing 3, 6 and 9 again → the matrix check in the test fails (the plan check alone does not catch it).

## Limitations

Not run: a real `soak` or `ao-readdir` without the fault build (stub tests and the CLI exit-1 test only), the end-of-run hash comparison on a real cluster that swaps a binary (unit-tested), anything over RDMA, 6 or 9 members. `host_env` covers the driver's work directory only; remote disks and HCAs stay unrecorded, so A5 stays class (b). The identity gate stays NOTRUN when the build id is missing or unreadable, before any comparison. The Mac cannot run the driver test to completion (`/proc`); the host ran it at the head.

## Reproduction

Upload a gzipped `git archive` of the commit, build as above on a Linux host, run the commands in the table, delete the trees with `~/bin/edelete --force --delete`.
