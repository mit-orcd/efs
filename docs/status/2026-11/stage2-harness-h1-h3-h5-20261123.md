# Stage 2 harness changes H1, H3 and H5 (Task S2, Nov 23)

**Verdict: PASS for the three harness changes** (driver test, plan check and two real `identity` runs); no Stage 2 item, K row, checklist mark or ledger row changes because of it. Related: [run map](stage2-run-map-20261122.md) (items A1, A5, D5; section "Harness changes").

- **Purpose:** the Stage 2 harness changes of the run map that need no user answer. No product code changed.
- **Tested source:** branch `claude/s2-stage2-harness-228835`, commit `c99502431332057a9c0679c3c48eca15dd00b076` (changes `scripts/qualify.py`, `scripts/qualify_matrix.json`, `tests/test_qualify_driver.py`). Built on node9900 from `git archive` of that commit: `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=c99502431-cand EFS_GIT_BRANCH=claude/s2-stage2-harness-228835` (10.5 s, rc 0); all three report `c99502431-cand`.
- **Environment:** node9900 (RHEL 9, Python 3.9.25, xfs), TCP loopback, three members, ports 21140 and 21100. `uptime`: load average 2.08, 3.62, 4.26 before and 2.09, 3.51, 4.21 after.

## What changed

| Id | Change | Item |
| --- | --- | --- |
| H5 | Matrix item D5 lists `once` (the gate runs in `loopback-3`, skipped at 6 and 9); the five `disks` notes say what is now recorded | D5, A5 |
| H3 | Every gate's `result.json` has `host_env`: work dir, mount point, filesystem type, mount options, free and total bytes; with `--rdma-dev` also the device's presence, GUID and firmware | A5 |
| H1 | The `identity` gate fails when the binaries' build id carries no prefix (7 or more hex digits) of `--candidate`; it records sha256 of `efsd`, `efs-fuse`, `efs-mgmt` (and `tests/faults/efsd` when built) per host in `identity-*.json` and the gate fixture; a selected `ao-readdir` or `soak` with no `tests/faults/efsd` ends the run before any cluster starts, with one message and a `_preflight` FAIL record | A1, C4, E4 |

The binary reports `EFS_GIT_DESCRIBE`, not `EFS_GIT_ID`, so the comparison is against the commit prefix inside the describe string; a build whose describe carries no commit digits cannot match and fails. A build with no git metadata stays NOTRUN. A cluster description without a frozen commit compares nothing. The setup-failure gate reason now reads "setup refused:" (it also covers the preflight).

## Runs

| Run | Command (in the tree built above) | Exit | Result |
| --- | --- | ---: | --- |
| Driver test | `python3 tests/test_qualify_driver.py` | 0 | PASS (Linux, at `c99502431`; the H5 matrix check was added after that run and ran on the Mac only, plus `py_compile` on node9900; on the Mac the test stops at the `/proc`-only `_node` part, after the new checks) |
| Plan check | `python3 scripts/qualify.py plan --matrix scripts/qualify_matrix.json --check` | 0 | 26 items, 5 topologies OK |
| `identity`, right candidate | `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate c99502431332057a9c0679c3c48eca15dd00b076 --work W --out O --gates identity --port-base 21140 --private-port-base 21100` | 0 | gate PASS; sha256 efsd `0d2ccda3a885…`, efs-fuse `cd612ca76854…`, efs-mgmt `9f084accfd40…`; `host_env` xfs, `rw,relatime,attr2,inode64,logbufs=8,logbsize=32k,noquota`, 1.84 TB free |
| `identity`, wrong candidate | same with `--candidate 0123456789abcdef0123456789abcdef01234567` | 1 | gate FAIL: build identity `c99502431-cand (branch claude/s2-stage2-harness-228835)` does not carry the `--candidate` commit |

## Mutants (each killed by `tests/test_qualify_driver.py`)

- H1 compare: replace the prefix test in `candidate_mismatch` by `if True:` → the wrong candidate passes, assertion fails.
- H1 early refusal: make `preflight` return at once (`if True:`) → the missing-fault-tree check gets `None`.
- H3: drop `host_env` from the `GateRun` record → `KeyError: 'host_env'` in the stub run.
- H5: restore the old D5 topologies (3, 6, 9) → the new matrix check in the test fails (`D5`, `6-member`, only `d5-expiry`, which is skipped there). The plan check alone does not catch it.

## Limitations

Not run: the preflight on a host with a real missing `tests/faults/efsd` (covered by the unit test only); an RDMA run (`host_env.rdma` is unit-tested against an absent device only); six or nine members. `host_env` describes the driver's work directory, not remote hosts. Raw logs and result files: node9900 `~/efs-artifacts/s2-20261123/` (user erbmi1; `SHA256SUMS` sha256 `559a35cb9a1b0f1df2b3d5d8d6ff09235c3804626a86380cf6f8ac51fc6e80fc`); trees deleted.

## Reproduction

Build as above, then the commands in the table; delete the work and source trees with `~/bin/edelete --force --delete`.
