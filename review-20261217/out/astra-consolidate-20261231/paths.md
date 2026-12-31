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
