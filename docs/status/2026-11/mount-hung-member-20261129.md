# A mount with one hung member (Nov 29)

**Verdict: PASS on intel2 over TCP.** On devel `4e872f068` a background
`efs-fuse` mount of a three-member cluster whose first member accepts
connections and never answers fails; with the fix it comes up in 19.1 s.
RDMA was not run. The full gate is NOTRUN.

- **Purpose / gate:** K202, a mount must come up with one member hung (blocks alpha).
- **Source:** before: devel `4e872f068` (bootstrap in the daemon child, K197) and
  `fea6134da` (before that change). After: `bfa10de37` (product code:
  [`main.c`](../../../src/client/efs_fuse/main.c),
  [`node_cache.c`](../../../src/client/node_cache.c)) with the test of `cde30149a`.
- **Binaries (`efs-fuse` sha256):** `fea6134da` `45547618…`, `4e872f068`
  `788c5e9e…`, fix `45ffd64b…`.
- **Environment:** intel2, Linux 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python
  3.12.15. Three members on 127.0.0.1 (ports 18800 to 18899), fault daemon
  `tests/faults/efsd`, TCP, one mount at a time.

## What a user sees

One member hung means: it completes the TCP handshake and never sends a byte
(`SIGSTOP` here).

| | before (`4e872f068`) | with the fix |
|---|---|---|
| `efs-fuse SEED… MNT`, first member in the list hung | exit 1 after 30.3 s, `did not start serving within 30s`, nothing mounted: every file call on `MNT` reaches the directory underneath | exit 0 after 19.1 s, mounted, `ls` works |
| the same with `-f` | serving after 103.9 s | serving after 19.1 s |

## Cause

Each start-up step that met the hung member waited the 30 s I/O wait for it:
discovery, the Raft root poll and the membership view. In the background all of
them run inside the launcher's 30 s window.

## Change

- Discovery and the membership view wait 3 s for the protocol declaration (the
  wait `protocol_check` already used); the replies keep the 30 s I/O wait.
- The Raft root poll skips members `protocol_check` found silent.
- The launcher prints `did not start serving within 30s` only when it waited that
  long, otherwise `efs-fuse exited before serving` after the child's own error.
- Session start is unchanged.

## Results

Seconds until the mount serves, or until the command fails. Endpoints in node
order; both groups led by a member that answers. The fix column is the whole test
run once step by step and three more times in one piece (154 to 163 s, all
PASS); single hung members repeated within 0.1 s.

| hung member(s) | how | `4e872f068` | fix |
|---|---|---|---|
| 1 | background | **fails, 30.3** | mounted, 19.1 |
| 1 | `-f` | mounted, 103.9 | mounted, 19.1 |
| 2 | background / `-f` | mounted, 3.1 / 3.1 | mounted, 3.2 / 3.1 |
| 3 | background / `-f` | mounted, 3.2 / 3.1 | mounted, 3.2 / 3.1 |
| 1 and 2 | background | fails, 30.3 | fails, 30.3 |
| 1 and 2 | `-f` | still running at 150, then killed | fails, 62.3 to 65.4 |
| no cluster at the endpoint | background | exit 1 at once, claims a 30 s wait | exit 1 at once, `exited before serving` |

- The second and third positions already passed before the fix: discovery, the
  root poll and the view stop at the first member that answers. They are guard
  cases, not reproductions.
- First member hung, with the fix: 3 s discovery, 3 s `protocol_check`, 3 s view,
  and session start's two 5 s waits.
- Two hung (no quorum), `-f`: 18 s of declaration waits, then session start gives
  up after about 47 s with `Could not establish the mount session (resource busy)`.
  In the background the 30 s window ends first and says so.
- `fea6134da`, first member hung: mounted after 103.9 s in the background (104.0
  with `-f`); with member 2's endpoint listed first, 73.8 and 73.7 s. So before
  K197 the mount was slow, not absent. On `4e872f068` the member-2-first order
  also failed in the background at 30.3 s (`-f` 73.4 s).

Other checks on the fixed tree, all PASS: `test_member_view`, every case of
`test_node_waiter_cut.py` that the Makefile lists, `test_put_drain`,
`test_k106_commit_cut`, the declaration gate, RDMA fork, address parser,
connection checkout, node re-probe, probe exchange, PUT retry, resolver and live
protocol version tests (33 runs, in a private network namespace); the four
`k109_stalled_member_unmount.py` modes; `test_k106_inflight_live.py commit`.
No build warning in the two changed files, no kernel error.

The first run of the K109 three-unmount mode timed out because the run script
had not built `efs-bench`; built, it passed. The first two-hung runs reported a
test failure because the test matched error lines without their time stamp, and
its bound for `-f` (60 s) was a guess; `cde30149a` corrects both from the
measurement.

## On the head merged with wave 155

`f2e85ebf7` (devel `199f48cd0` merged, no conflict, no change to the two product
files) on intel2, same configuration, `efs-fuse` `10e8f018…`: the whole new test
PASS in 154 s (member 1 hung 19.1 s both ways; members 2 and 3 3.1 s; two hung
30.3 s background, 62.3 s `-f`), the 33 unit and source runs, the four K109
modes and `test_k106_inflight_live.py commit` all PASS; no build warning in the
two files, no kernel error. One earlier attempt did not connect to the host and
ran nothing. Logs: `merged-logs.tgz` `a46e1534…` in the same folder.

## Limits

- TCP only. The declaration precedes the RDMA upgrade; not measured.
- A member that answers the declaration and then hangs still costs 30 s in each
  step that asks it.
- A member that needs more than 3 s to answer the declaration is passed over by
  discovery and the view. `protocol_check` already counted such a member down.
  New, from reading, not run: if it is the only endpoint on the command line
  (how `scripts/client.sh` is used with one seed), the mount now fails with
  `Could not discover cluster from any bootstrap node` where it waited up to
  30 s. `efsd` listens before it starts its Raft host and accepts only after, so
  a member that is restarting is in that state for as long as that start takes
  (not measured). Discovery has one try; the view retries.
- `efs-bench` and the other callers of the two functions get the same 3 s wait.
- With the first member hung, a background mount spends 19 s of the launcher's
  30 s in these waits. All timings are of one test at a time, none under a
  loaded 8-job gate.
- Session start's two 5 s waits remain when the first member is hung.
- The member-2-first endpoint order was not rerun with the fix.

## Reproduce

```sh
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
python3 tests/test_mount_silent_member.py
```

Needs `/dev/fuse` and `fusermount3`. Cases can be named as arguments
(`background-1`, `two-silent-foreground`, …). The test stops its members and
unmounts. For the before column copy the test into a tree of `4e872f068`.

Logs and the intel2 run scripts: `~/efs-artifacts/mount-bootstrap-20261129/`
(`SHA256SUMS`; `repro-logs.tgz` `a6adb465…` for `fea6134da` and the first
`4e872f068` runs, `fix-logs.tgz` `fed3e107…` for the fix and the extended
`4e872f068` runs).
