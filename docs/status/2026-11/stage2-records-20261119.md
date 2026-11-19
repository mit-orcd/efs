# Stage 2 records: A2 profile, A6 count, A8 deployment inputs, A5/A11 matrix (Nov 19)

**Verdict: records brought current; no qualification run, so every
qualification item stays NOTRUN.** Documentation and harness data only; no
product code, no cluster touched. Source: devel `984751cf3`, branch
`claude/stage2-records-8ce498`. Items: A2, A5, A6, A8, A11 of the
[alpha checklist](../alpha-1.0-2plus1-checklist.md). The checklist is not
edited here; the line changes to apply are under
[Proposed checklist changes](#proposed-checklist-changes).

Reproduce:

```bash
python3 scripts/env_inventory.py --check docs/how-it-works/settings.md
python3 scripts/qualify.py plan
python3 tests/test_qualify_driver.py    # Linux only (reads /proc)
grep -rnw EFS_RAFT_APPLIED_INTERVAL_MS ~/git/devops/nuc-efs   # devops at 8bc872e
```

## A2: the alpha profile

Values are read from the code at `984751cf3`, not from the older pages.

| Choice | Alpha value | Where it comes from |
| --- | --- | --- |
| Transport | `EFS_TRANSPORT` default `auto`: RDMA when an active verbs device exists, else TCP; `tcp` and `rdma` are explicit (`rdma` never downgrades silently). The alpha profile is RDMA: set `EFS_TRANSPORT=rdma` and `EFS_RDMA_DEV`; a run records what `auto` resolved to | `src/common/rdma.c:104` (`efs_rdma_transport`); [settings.md](../../how-it-works/settings.md) lines 47-50, 81 |
| RDMA device inputs | `EFS_RDMA_DEV` (default `auto`, chosen from the route to the peer), `EFS_RDMA_GID_INDEX` (`auto`), `EFS_RDMA_PORT` (1): hardware inputs | settings.md lines 47-49, 78-80 (`common/rdma.c`) |
| Direct I/O | always: fragment files open with `O_DIRECT`; a root that cannot do it is refused at startup; `--direct-io`/`--no-direct-io` are removed | `src/server/store.c:52-58` (open), `src/server/efsd.c:1199-1207` (startup refusal), `efsd.c:1084` (removed flag) |
| `.efs` commands | on: the versioned cluster commands-policy is the only authority, default mask 3 at version 0; `EFS_COMMANDS` and `EFS_COMMANDS_SERVER` are refused | `src/mgmt/efs_mgmt.c:3413` (default `mask=3 version=0`), `src/server/raft_host.c:13476` and `13758-13760` (policy is the only authority; query tracking and the catalog worker always run), `src/common/common.c:149` |
| Background packing | on, built in: `server_packer_start` always runs after the Raft host; waits are constants (min age 60 s, back-off 30 s, idle 60 s, daily compaction at minute 180), shortened only by `EFS_FAULT_PACK_*` in `EFS_FAULTS` builds | `src/server/efsd.c:1551`, `src/server/packer.c:1637-1650` |
| Containers | off: no container engine in `src/` or `include/` (only a refusal of the old format in `src/kv/kv_lsm.c:598`); D37 removed it | `src/kv/kv_lsm.c:598`; [architecture-full.md](../../how-it-works/architecture-full.md) D37 |
| Expiry | off by default, qualified off and on (D43): the cluster expiry policy (version 0, no row) is the only control, set at run time with `efs-mgmt expiry-policy NODE:PORT cluster set on\|off VERSION`; `EFS_EXPIRY` is refused. The `d5-expiry` gate turns it on and off | `src/mgmt/efs_mgmt.c:1875-1880` ("Off (version 0, no row) until an operator sets it; runtime, no restart"); settings.md line 299 |
| Raft batching, KV bloom, disk query backend, 16-chunk prefetch, unmount revoke | one behavior, built in (A7, D42) | [A7 evidence](../2026-10/a7-removals-20261024.md) table |
| Storage | one root per node qualified; quota per node; `efsd --writers` default 8 | settings.md lines 34, 367; `scripts/qualify_matrix.json` `dimensions.storage` |
| Numeric tunables | built-in values; 8 of 40 audited are justified operator configuration | [A8 page](a8-tunables-20261110.md) |

Doc drift found while reading (not edited, the guides are outside this task):

- `docs/how-it-works/settings.md:379` still says `efs-mgmt expiry-policy` and
  the other expiry commands are "development build only" and "Compiled out of
  the product (D42)". D43 (Oct 25) put expiry in every build.
- `docs/using/alpha-1.0-surface.md:48` says A8 "has not justified" `--writers`;
  the A8 page lists `--writers` as justified operator configuration (bounded
  0..64).

## A6: settings inventory against devel

`python3 scripts/env_inventory.py --check docs/how-it-works/settings.md` at
`984751cf3`: **PASS**, `138 variables read, 1 environ scanners, 13
compile-time modes, 61 removed`. Every reader, mode and removed name has a
row, so the inventory is current and needs no edit.

| | Variables read | Removed (refused at startup) | Compile-time modes |
| --- | --- | --- | --- |
| Before (Oct 24, `a2326a369`, checklist A6) | 139 | 19 | not recorded there |
| After the branch merge (Oct 24) | 127 | 19 | |
| A8 numeric audit (Nov 10) | | 61 | |
| Now (`984751cf3`) | **138** | **61** | **13** |

The count of 138 is higher than the 127 recorded on Oct 24 although 42 more
names were removed since: variables were added by later work (K-row fixes and
`EFS_FAULT_*` hooks in `EFS_FAULTS` builds). The inventory classifies each;
the gate fails an unclassified one. Not re-broken-down by kind here.

## A8: deployment-input review (built-in against launch defaults)

Read-only review of `~/git/devops/nuc-efs` at `8bc872e` (Oct 24, "drop the
settings EFS D42/A7 removed") and `~/git/cluster/clusters/orcd-mini.env`. Not
edited. Launch inputs and what each overrides:

| Launch input | Where | Launch value | Built-in default | Verdict |
| --- | --- | --- | --- | --- |
| `EFS_TRANSPORT` | `env.sh:41` (all clusters); `orcd-mini.env:18`, `amd.env:14` | `tcp` unless the cluster env says `rdma` (orcd-mini, amd) | `auto` | Deployment input, justified. The devops default `tcp` differs from the built-in `auto`: a cluster env without the line runs TCP even on a host with an RDMA device. The alpha profile is RDMA, so every RDMA cluster env must say so |
| `EFS_RDMA_DEV` | `env.sh:42`, `orcd-mini.env:19` (`mlx5_0`), `amd.env:15` (`rxe0`) | empty or the named device | `auto` | Deployment input, justified; empty means the built-in `auto` |
| `EFS_RDMA_GID_INDEX` | `env.sh:43`, `amd.env:16` (`1`) | empty or `1` (Soft-RoCE) | `auto` | Deployment input, justified (hardware) |
| `EFS_POSIX_JOBS` | `intel.env:19`, `orcd-mini.env:20`, `env.sh:103` | `4` (gc.sh falls back to 1) | none in the product (a test-driver input) | Not a product setting; outside the matrix |
| `EFS_RAFT_APPLIED_INTERVAL_MS` | `intel.env:23` (`${...-1000}`), forwarded and checked by `start.sh:11-25` and `start.sh:99` | `1000` on the intel cluster only; unset elsewhere | **100** (`server/raft_host.c:12943`, bounds 10..1000) | **Differs; see the question below** |
| `EFS_READ_PROF` | `start.sh:11` | forwarded only when set | off | Observability, not behavior |
| `EFS_LOGROTATE_CRON` | `start.sh:72`, `orcd-mini.env:23` | `0` on orcd-mini | `1` | Deployment housekeeping, not an efsd setting |
| `QUOTA` | every cluster env, `start.sh:127` (`--quota`) | nuc 187.5G, amd 37.5G, intel 400G, orcd-mini 720G per node | none (required) | Deployment input, justified |
| node ports, addresses, stores | `PORTS`, `NODE_ADDRS`, `STORDIRS` | per cluster | none | Deployment inputs |

No removed setting is set or forwarded by the launch scripts (checked Nov 9,
unchanged at `8bc872e`). No `--writers`, no numeric tunable other than
`EFS_RAFT_APPLIED_INTERVAL_MS`, and no fault hook is set by any launch
script. The checklist's A10 remark that the portal and gateway settings were
not checked still stands; this review did not read them either.

Two further findings from this read:

1. **orcd-mini has four daemons, the devops env manages three.**
   `clusters/orcd-mini.env` lists `NODES=(n1 n2 n3)`, ports 17432-17434;
   n4 (`10.1.99.1:17435`, store `/data1/efs/n4`) is started by
   `scripts/evidence/orcd-mini/task_k_mini_fourth.sh`, outside `start.sh`
   and `stop.sh`. An orderly restart through devops leaves n4 on the old
   build (see
   [batch O](orcd-mini-batch-o-20261109.md) and
   [K01b](k01b-stop-sh-patch-20261110.md)). The matrix now says so.
2. `start.sh:99` hard-codes `100` as the running daemon's default
   `EFS_RAFT_APPLIED_INTERVAL_MS`; if the built-in default ever moves, that
   check silently disagrees.

## A5 and A11: the matrix repair (`scripts/qualify_matrix.json`)

`python3 scripts/qualify.py plan`: `26 items, 9 topologies OK` (was 10).

- **Hosts.** New `allowed_hosts` block: amd, xorinox, nuc, intel1, intel2,
  node9900, node9901, fstor007. The only topology naming a host outside it was
  `fcstor-4x1-tcp` (fcstor012-015); it is **removed**. The Nov 9 review's
  "seven of ten topologies name withdrawn lab hosts" is out of date: the five
  Mac-adjacent hosts are allowed again (Nov 10, Nov 12), so the `bare-metal-*`,
  `nuc-private-3` and `intel-4x2-tcp` entries stay, still BLOCKED by firewalld
  or live-cluster approval as before. This session's rules mark amd, nuc, xorinox,
  intel1 and intel2 unavailable today; that is availability, not the
  allowed list. Question for the user below if they want those entries gone
  too.
- **`orcd-mini-rdma` now describes its four daemons** (n4 added at
  `10.1.99.1:17435`), `rdma_dev` `mlx5_0` (the live-harness gates need it),
  quota 720G per node, `containers: off`, the prerequisite that n4 is
  stopped and started outside devops, and `cannot_cover` "A4: all four
  daemons on node9901".
- **D46 waits.** `bare-metal-3/4/5-tcp`, the `3-host`/`4-host`/`5-host` cells
  and `dimensions.topology` carry `waits_on`: nothing is invented for them.
  The `4-host` RDMA cell reads "none"; `orcd-mini-rdma` is its nearest today
  (four members on one host).
- **A5 records.** Every topology now has an `a5` block (quota, disks, RDMA
  devices, mounts, clients, fixture overrides), and a shared `a5` block holds
  concurrency (4 POSIX jobs, 8 D3 writers, 4 queriers, 16 E4 threads) and
  the deadlines of `DEFAULT_FIXTURE`. "not recorded" is written where the repo
  has no value (the private stores' disks).
- **Numeric tunables** in `dimensions`: 33 (A8 open) becomes 8 justified of 40.
- `tests/test_qualify_driver.py` asserted the removed topology; it now
  asserts that no topology names a host outside `allowed_hosts`, that
  `orcd-mini-rdma` has four nodes, and the four-distinct-host shape on
  `bare-metal-4-tcp`.

Dry run: `tests/test_qualify_driver.py` needs `/proc`, so it runs on Linux
only (this Mac stops at line 733 on `node_identity`, past every changed
assertion). See [What was run](#what-was-run).

## Questions for the user

1. **D46: topologies and transports.** D46 names 3, 4 and 5 distinct storage
   hosts on fcstor007-011 (`/data1/01`), each over TCP and RDMA (six cells),
   and all 13 fcstor nodes. The fcstor hosts are off the list since Nov 12 and
   agents treat `/data1` as read-only. Which hosts carry the 3-, 4- and 5-host
   cells, and on which transport each? Only fstor007 and the two orcd-mini
   hosts have RDMA; no listed set of three distinct RDMA hosts exists. Is the
   13-node run still required, and on what?
2. **S1: seven rows still *proposed*** on the
   [surface page](../../using/alpha-1.0-surface.md): `--writers` (out;
   A8 now justifies it, line 48), `sync-status` (in), `pack-compact` (in),
   `raft-resync` (in), `shrink-quota` (out), `raft-step-down` (out),
   `data-commit` (out). Accept the proposed in/out marks, or change which?
   **F12:** efsd ports accept the mutating `efs-mgmt` commands without
   authentication (surface page line 90). Accept for alpha, document as a
   known limit, or add authentication before alpha?
3. **A8: `EFS_RAFT_APPLIED_INTERVAL_MS`, 1000 ms against 100 ms.** The intel
   launch (`intel.env:23`) sets 1000 ms; every other launch and the built-in
   value is 100 ms. The setting bounds replay after a restart (the daemon
   also caps the deferred tail at 1024 entries). Which value is the alpha
   profile? If 100 ms, the intel env drops the line; if 1000 ms, A2 and the
   matrix record it and the qualification runs set it. Nothing was changed.
4. **Hosts.** Keep `bare-metal-*`, `nuc-private-3` and `intel-4x2-tcp` in the
   matrix (all on allowed hosts, blocked or approval-gated), or drop the ones
   you do not mean to use?

## Proposed checklist changes

For the coordinator, applied to `docs/status/alpha-1.0-2plus1-checklist.md`:

1. Line 1274-1281 (review paragraph): replace "seven of its ten topologies
   name the withdrawn lab hosts (amd, intel1, intel2, xorinox, nuc; the three
   `bare-metal-*` ones are BLOCKED), `fcstor-4x1-tcp` uses fcstor012-015 where
   fcstor015 refuses the test account's key, and `orcd-mini-rdma` still
   describes three daemons where the cluster runs four" with "Nov 19
   (records (link `2026-11/stage2-records-20261119.md` from the checklist)): the matrix has nine
   topologies; `fcstor-4x1-tcp` is removed (fcstor hosts left the list Nov
   12), `orcd-mini-rdma` describes its four daemons, and the `bare-metal-*`
   cells wait for the D46 topology ruling".
2. A2 (line 1292): append "**Nov 19 recorded**
   (page (link `2026-11/stage2-records-20261119.md#a2-the-alpha-profile` from the checklist)): RDMA
   (`EFS_TRANSPORT=rdma`, built-in default `auto`), `O_DIRECT` only, `.efs` on
   by the cluster commands-policy, packing built in, containers absent,
   expiry policy off by default and qualified off and on. Not closed: no run
   has used this profile as a frozen candidate (A1)."
3. A5 (line 1317): append "**Nov 19:** the matrix carries an `a5` block per
   topology (quota, disks, RDMA devices, mounts, clients, concurrency,
   deadlines, fixtures); the live values wait for the D46 topologies."
4. A6 (after "127 on the branch", line 1344): append "**Nov 19:**
   `env_inventory.py --check` PASS at `984751cf3`: 138 variables read, 13
   compile-time modes, 61 removed."
5. A8 (after "stays open for the deployment-input review", line 1417): append
   "**Nov 19:** the deployment-input review is written
   (page (link `2026-11/stage2-records-20261119.md#a8-deployment-input-review-built-in-against-launch-defaults` from the checklist)):
   one difference, `EFS_RAFT_APPLIED_INTERVAL_MS` 1000 ms (intel) against 100
   ms, for the user; the devops `EFS_TRANSPORT` default is `tcp` against the
   built-in `auto`; portal and gateway settings not read."
6. A11 (line 1476-1480): replace "`orcd-mini-rdma` ... three" mentions and the
   "Task V's user-selected fcstor012-015 private TCP topology" sentence with
   "the fcstor topology is removed (Nov 12 host list)".
7. S1 (end of the Nov 9 correction): "Nov 19: the questions are on the
   records page (link `2026-11/stage2-records-20261119.md#questions-for-the-user` from the checklist)."

## What was run

| Command | Where | Result |
| --- | --- | --- |
| `python3 scripts/env_inventory.py --check docs/how-it-works/settings.md` | Mac worktree | exit 0, PASS (138 / 1 / 13 / 61) |
| `python3 scripts/qualify.py plan` | Mac worktree | exit 0, `26 items, 9 topologies OK` |
| `python3 tests/test_qualify_driver.py` | Mac worktree | stops at line 733 on `/proc` (Linux only), after the changed assertions |
| `python3 tests/test_qualify_driver.py` | fstor007, source tree copied to `/tmp/efs-stage2rec-1` (load 2.2, deleted after with `edelete`) | PASS (all sections, final line `_node start/stop PASS`) |
| `python3 tests/test_soak_driver.py` | same tree | PASS (rc 0) |

## Not verified

- No qualification run, no host check of the `orcd-mini` n4 member id or
  quota (`task_k_mini_fourth.sh` and the batch O page were read; the id 4 is
  inferred from the join order).
- Portal and gateway settings (A10 remainder).
- The A6 breakdown by kind was not recomputed.
- Disks for private stores are "not recorded".
