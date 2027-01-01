**The only remote host used in A was fcstor003. All twelve build screens exited.**

| Part | Host | Retained paths |
|---|---|---|
| A | local | `/Users/mike/git/efs-wt-astra-consolidate` on `astra/consolidate-105` |
| A | fcstor003 | `/home/erbmi1/orcd/scratch/efs/astra-cons-20261231/<id>/{src,tmp,run.sh,summary,build,unit-*,exit}` and `/data1/13/astra-cons-20261231/<id>` for each 12-character merge in [A](a-joins.md). |
| A | fcstor003 | Failed units printed `/tmp/efs-gc-a-uqB8N4`, `/tmp/efs-gc-a-ZXbupz`, `/tmp/efs-gc-b-DFghGN`, `/tmp/efs-gc-b-P6vcFm`, `/tmp/efs-k493-joevfU`. These are C unit fixtures. |

```sh
findmnt -T /data1/13 -n -o TARGET,FSTYPE
cd "$HOME/orcd/scratch/efs/astra-cons-20261231"
grep -h 'efs-test: kept' */unit-* | sort -u
```

## B

**No build hold remains.** All screens ended. The tracker returned HTTP 200 on release.

| Host | Paths | Purpose |
|---|---|---|
| fcstor003 | `$HOME/orcd/scratch/efs/astra-cons-20261231/{581d3499c3b3,7a1711b8fcea,5c21e478512e,6866cf6e3b1d}` | Joined, baseline, repaired build and K670. Includes *.summary, *.exit, *.sh, *.log and the sanitizer subtrees btsan, basan, fixtsan, fixasan. The first merge archive also received its settings inventory input. |
| fcstor003 | `/data1/13/astra-cons-20261231/{581d3499c3b3,7a1711b8fcea,5c21e478512e,6866cf6e3b1d}`, `/tmp/efs/mounts/astra-cons` | Private stores, scratch, mount directories. No active mount at handback. |
| fcstor003 | `/tmp/efs-k493-joevfU.away` | K493 also renamed its original fixture. |
| Local | `artifacts/astra-cons-20261231/{d71917519409,04f014047102}` | Ignored source extracts for diagnostics and map attribution. |

```sh
findmnt -rn -o TARGET | grep astra-cons
screen -ls | grep ascons
curl -sS -H 'Content-Type: application/json' -d '{"session_id":"astra-consolidate-20261231","host":"fcstor003"}' http://127.0.0.1:8765/api/release
```

## C · Both tracker holds returned

| Host | Retained paths | State |
|---|---|---|
| Shared | `$HOME/orcd/scratch/efs/astra-cons-20261231/{tcp,tcp3,rdma}` | Formation, nodes.py, per-process logs and status. tcp3 includes old-files, remaining, notes.sh, gc.sh, probes.sh, named.sh, umount.sh and debug.log. Both completed runs have attach.sh, posix.sh and five TSVs. |
| Shared | Same parent, `d8751349e343/{src,tmp}` and the fixtures, prior, owed, cutoff jobs and logs | Protocol 33 test declarations and K479 link repair. |
| fcstor012 | `/data1/13/astra-cons-20261231/{tcp,tcp3,rdma}` | First formation and both fresh store sets, n1 through n3 where started. All stopped. |
| fcstor003 | `/data1/13/astra-cons-20261231/{tcp3,rdma,d8751349e343}` | Private client scratch and fixture stores, K493 displaced directory, logs, journal images, reverted K271/K356 test sources under prior. |
| fcstor003 | `/tmp/efs/mounts/astra-cons/{tcp,tcp-peer,rdma,rdma-peer,astra-cons-20261231}` | Detached, no remaining test screens. |

```sh
# After client exit, in the corresponding shared tcp3 and rdma directories
touch finish
tail -5 member.log
findmnt -rn -o TARGET | grep astra-cons
screen -ls | grep ascons
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' -H 'Content-Type: application/json' -d '{"session_id":"astra-consolidate-20261231","host":"fcstor003"}' http://127.0.0.1:8765/api/release
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' -H 'Content-Type: application/json' -d '{"session_id":"astra-consolidate-20261231","host":"fcstor012"}' http://127.0.0.1:8765/api/release
```

## D · Final hold returned

**The last check on fcstor003 found zero matching mounts, screens and client or member processes. The tracker returned HTTP 200.** The directories below were retained.

| ID | Under `$HOME/orcd/scratch/efs/astra-cons-20261231/<ID>` | Under `/data1/13/astra-cons-20261231/<ID>` |
|---|---|---|
| bab72fe12972 | src, units1 script and logs | units1 |
| 6a2f0a28f825 | src, units2 and dirmeta scripts and logs | units2, dirmeta including current.c and current |
| bddc01119b80 | src, write4 and edge4, tsan4, units4.log and per-command logs | write4, edge4, burst, c-*, d173-boundary, inspect, k110 and race fixtures |
| 404c0a326145 | src, quota5, tsan5a and units5a.log, including separate live481.log | quota5, full-5iw6e385, c-upr_raqw and other c-*, burst, d173-boundary, inspect, k110 and race fixtures |
| 191ce4eab304 | src, commit5, tsan5b and units5b.log, span6 and length8 | commit5 including sanitizer scratch, span6/span.c and span, length8/len*, c-*, burst, d173-boundary, inspect, k110 and race fixtures |
| 581d3499c3b3 | Additional fault8src extract, fault8 and hook8 logs and scripts | fault8, hook8, refuse-*, full-wdv7vylw, cluster-_lliorxg and cluster-j7sd52da |
| Mount host | `/tmp/efs/mounts/astra-cons` | Detached mount directories |

The job names above identify .sh, .summary and .exit files. Individual program logs sit alongside them. The two K249 outcome directories are hook8/k249-out-_3mfdfcl and hook8/k249-out-vrlhzy2q. K252 used hook8/efs-k252-k3_4vriq. C's tcp3 logs also provided the K568 and K581 diagnoses.

```sh
cd "$HOME/orcd/scratch/efs/astra-cons-20261231"
date -u
for d in bab72fe12972 6a2f0a28f825 bddc01119b80 404c0a326145 191ce4eab304; do
  echo "$d";ls "$d"/*.sh;ls "/data1/13/astra-cons-20261231/$d"|xargs
done
grep -h -E 'fixture |^kept store|^work tree:' 581d3499c3b3/{armed252,armed249}.log |cut -c1-230
findmnt -rn -o TARGET | grep astra-cons || echo no-astra-mounts
screen -ls |grep ascons || echo no-ascons-screens
ps -u "$(id -un)" -o pid=,comm=,args= |awk '$2 ~ /^(efs-fuse|efsd|efs-mgmt|fullwait-client)$/ && /astra-cons/ {print $1,$2;n++}END{print "named client or server processes:",n+0}'
# Local tracker
curl -sS --max-time 10 -w '\nHTTP %{http_code}\n' -H 'Content-Type: application/json' -d '{"session_id":"astra-consolidate-20261231","host":"fcstor003"}' http://127.0.0.1:8765/api/release
```

## Round 2

Both tracker holds released with HTTP 200. The screens finished and all temporary mounts detached. The shared root below is `$HOME/orcd/scratch/efs/astra-cons-20261231`. Host-local test roots are under `/data1/13/astra-cons-20261231`. Each id names a directory below the corresponding root.

| Host | Ids | Retained contents |
|---|---|---|
| fcstor003 | `dc6958ce73db`, `2b425954fe5f` | Storage builds, store tests and logs, including the first run that exposed the second obsolete length assertion. |
| fcstor003 | `26bf711a5e9f` | FINISH and store checks, measurement binaries in src/tests, Q2 driver and client logs (q2bat), Q3 probe and timing (resizes), preliminary script diagnostics. |
| fcstor012 | `26bf711a5e9f` | q2members/n1 through n3 on XFS. q2nodes contains the shared formation logs and status. The earlier setup left memberQ2 scratch and q2cluster on the shared side. |
| fcstor003 | `929ece6ccb63` | Reread test archive, scripts, logs and scratch. |
| fcstor003 | `6cabf28136a5`, `6b8e695da414` | Intermediate K481 reproductions and controls, including fullcheck and focus. |
| fcstor003 | `5182807b6c67` | Verified source and builds, focus, lists, san, tcppos, rdmapos, per-test stores, sanitizer builds and logs, TSVs, screen scripts, summaries and exit files. |
| fcstor012 | `5182807b6c67` | tcpnodes/n1 through n3 and rdmanodes/n1 through n3 on XFS. Member and client logs are shared in postcp and posrdma. |
| fcstor003 | `/tmp/efs/mounts/astra-cons/` | Detached tcp, tcp-peer, rdma, rdma-peer and astra-cons-20261231 test directories. |

## Round 3

The shared root on fcstor003 is `$HOME/orcd/scratch/efs/astra-cons-20261231`. The host-local XFS root is `/data1/13/astra-cons-20261231`. Append each id to either root. The jobs used the normal erbmi1 login.

| Id | Shared files | Host-local subdirectories |
|---|---|---|
| `052a29367578` | Source archive tree, build, K505, K391 and K355 logs, bounds script, summary and exit file | `bounds/` |
| `a0a56826e6fd` | Source archive tree, build and store logs, creates script, summary and exit file | `creates/` |
| `3da8dea1a904` | Verified source tree and build, named case logs, `fast.log`, `tsan.log`, `asan.log`, sanitizer builds and logs under `tsan/` and `asan/`, scripts, summaries and exit files for focus, measure, fast and san | `focus/`, `measure/` with `t1_tables.c` and its executable, `fast/`, `san/` |

`3da8dea1a904/measure.sh` uses the earlier Q3 probe at `26bf711a5e9f/src/tests/q3tables.c`. The measurements are in `3da8dea1a904/measure.summary` and `26bf711a5e9f/resizes.summary`.

The tracker released fcstor003 with HTTP 200. No Astra screens, mounts, member or client processes remained.
