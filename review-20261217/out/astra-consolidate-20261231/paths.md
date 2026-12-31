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
