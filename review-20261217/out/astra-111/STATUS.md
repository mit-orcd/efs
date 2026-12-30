| Row | State | Call and errno before and after | Test commit | Change commit | Tests run and result | Left on hosts (full paths) |
|---|---|---|---|---|---|---|
| K467 | stopped | chown −1 EIO after mode alone, unchanged | 4de4b00800f8 | — | Mount count PASS, unit FAIL as expected | fcstor005 `/data1/11/astra111-467-count`, `/data1/11/astra111-467-count/src`, `/data1/11/astra111-467-count/k467-pdu30m52`, `/tmp/efs/mounts/astra111-467-count` |
| K408 | repaired | Write and sync results unchanged, stepped wall clock no longer shifts five Linux waits | 238f963cc9e0, b6c5a5234ba5, b788f1fc03d8, 859701f0e9e7 | d5627d504f0b, 7030bc917057, 1519319cab86, 4d7f6d1710c9 | 4 red then green, 27 units, 96 peer reads, 13 TSan and 14 ASan PASS | fcstor005 `/data1/12/astra111-408-units`, `/data1/12/astra111-408-units/src`<br>fcstor004 `/data1/11/astra111-408-mount`, `/data1/11/astra111-408-mount/src`, `/data1/11/astra111-408-mount/k408-0bfsg9i6`, `/tmp/efs/mounts/astra111-408-mount`<br>fcstor006 `/data1/12/astra111-408-san`, `/data1/12/astra111-408-san/src`, `/data1/12/astra111-408-san/tsan`, `/data1/12/astra111-408-san/asan` |
| K213 | repaired | pwrite and fsync succeeded, 1.22 s failed the old test, 1.58 s printed by the new one | 3c64f1fbeca1 | 6ea033153925 | Red and green unit, 7 driver checks, whole before and after with multi8 and multi2 | fcstor003 `/data1/12/astra111-213-base`, `/data1/12/astra111-213-base/src`, `/data1/12/astra111-213-base/efs-k122w-3ysoxt56`, `/data1/12/astra111-213-base/c-3egmjj3c`, `/data1/12/astra111-213-base/efs-k122w-3ho5253n`, `/data1/12/astra111-213-base/c-_firj8tj`, `/data1/12/astra111-213-base/efs-k122w-71eqns3k`, `/data1/12/astra111-213-base/c-hacz_c5v`, `/tmp/efs/mounts/astra111-213-base`<br>fcstor003 `/data1/13/astra111-213-new`, `/data1/13/astra111-213-new/src`, `/data1/13/astra111-213-new/efs-k122w-9vsz3d_p`, `/data1/13/astra111-213-new/c-6d7mth1h`, `/data1/13/astra111-213-new/efs-k122w-uen8pgzo`, `/data1/13/astra111-213-new/c-m3dw0ll4`, `/data1/13/astra111-213-new/efs-k122w-h_lxq6op`, `/data1/13/astra111-213-new/c-nhysx3u0`, `/tmp/efs/mounts/astra111-213-new` |
| K479 | shown | fsync data proof 0 with one good fragment, EIO when damage detected. No repair | d9c442c5e4af | — | Manual unit red, both controls and 3 existing units PASS | fcstor004 `/data1/13/astra111-479-damage`, `/data1/13/astra111-479-damage/src`, `/data1/13/astra111-479-damage/k479.ODTjvlA2` |
| K644 | dropped, below 5 % | fsync succeeded, no errno change | — | — | Three threads per call. 0.69% and 2.41%. Exclusive TCP 130.03 and 842.78 calls/s | fcstor005 `/data1/13/astra111-644-count`, `/data1/13/astra111-644-count/src`, `/data1/13/astra111-644-count/k644-dkziw16h`, `/tmp/efs/mounts/astra111-644-count`, `/data1/13/astra111-644-count/count`<br>fcstor005 `/data1/09/astra111-644-rate`, `/data1/09/astra111-644-rate/src`, `/data1/09/astra111-644-rate/rates-fpvt0uxf`, `/tmp/efs/mounts/astra111-644-rate` |

## Waiting for Mike

- K467 needs the K167 test harness added to scope or an agreed client interface and harness change with 1.0.10.

## Declined or skipped steps

- K467 repair and green checks NOTRUN. The required change to the K167 extracted handler harness is outside section 2.
- K213 consecutive lost-round count NOTRUN. Stock logging omits successful REPORT boundaries, and the ruling here authorizes only the timing verdict change.
- Both make runs NOTRUN test_cluster_stop.py (external cluster scripts absent), test_rdma_memcheck.py (valgrind/memcheck.h absent), test_rdma_xprt and test_rdma_segmented normal, interrupt, tcp-violation, deadline, burst, burst-asym and churn (no usable RDMA device in the TCP test environment). efs-build.sh skipped its Git checkout check in both source exports.
- Q3T and Q3R skipped mmap_write_read. mmap returned ENODEV on the private mounts (K005). No comparison of mmap behavior is claimed.
- K644 repair, A/B, sanitizer and larger write checks not triggered. The share stayed below 5% at both widths.

## Commits on astra/111 in order

- 4de4b00800f80820ee6e72f811ad0a62be7545bf K467: count SETATTR calls and expose a partial chown in manual red-k467
- 238f963cc9e039eab23a0bed8d43e3affd39d176 K408: step a fake wall clock during writeback drain
- d5627d504f0b4288a7dd62e77ba946ecdf332b3a K408: use a monotonic condition for writeback drain
- b6c5a5234ba501b361850354f9a6e96b37fb2d5d K408: step a fake wall clock during ticket admission and settlement
- 7030bc917057316e8bd3f7910c27f9696b371b16 K408: use a monotonic condition for ticket admission and settlement
- b788f1fc03d87d46aed99fde8a819766fc9a016a K408: step a fake wall clock during staging eviction
- 1519319cab86cc1bdf3a7712f4947be202dfd363 K408: use a monotonic condition for staging eviction
- 859701f0e9e76241cb03b115cde213fbcb4ed0f4 K408: step a fake wall clock during metrics report
- 4d7f6d1710c933cd322ee3764c520493b44a0183 K408: use a monotonic condition for metrics report
- 3c64f1fbeca1b8107be768c98480494ec867260d K213: require the whole-chunk driver verdict without a time cutoff
- 6ea03315392544cb92bb87b70cab2115cfd55dff K213: report whole-chunk latency without failing completed rewrites
- d9c442c5e4af6cccb8a1c1863da19dc2be7e1c80 K479: expose fsync success with a missing and a silently damaged fragment

## Repeating host commands

Use the tracker and host restrictions in sections 5–6 of the brief. Use a free eligible host with HTTP 200 for astra-111, send only one named commit at a time with `EFS_SRC_HOST=$host /Users/mike/git/efs/.claude/coord-scripts/send-src.sh "$id"`, and enter through `/Users/mike/git/efs/.claude/coord-scripts/orcd`. On the named fcstor host use the following with fresh run names, the listed slot, and the indicated 12-character commit. Run each body in the checked directory in a fresh foreground screen, check all selected ports, return the hold after the session ends. All paths below the listed top directories were retained.

```sh
set -euo pipefail
umask 027
export run id slot
test -w "$slot" && test "$(readlink -f "$slot")" = "$slot"
findmnt -T "$slot" -n -o TARGET,FSTYPE | grep -Eq "^/data1(/$(basename "$slot"))? +((xfs)|(ext4))$"
export root="$slot/$run" src="$slot/$run/src" mnt="/tmp/efs/mounts/$run"
mkdir "$root"
screen -D -m -S "$run" bash -c 'exec >"$root/summary" 2>&1
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 EFS_GIT_ID="$id" EFS_GIT_BRANCH=astra/111 EFS_GIT_DESCRIBE="$id"
export EFS_STORE_ROOT="$root" TMPDIR="$root" EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_EVIDENCE_PORTS=25200-25299 EFS_TRANSPORT=tcp EFS_TEST_NORMAL_UNMOUNT=1
export LD_LIBRARY_PATH="$HOME/efs/libfuse/3.18.3/lib"
mkdir "$src"
repo="$HOME/orcd/scratch/efs/efs-src.git"
ref="src/$id-tree"
git -C "$repo" rev-parse --verify --quiet "$ref^{tree}" || ref="$id"
git -C "$repo" archive "$ref" | tar -x -C "$src"
cd "$src"
# Insert the row commands here, quoting single quotes for the outer shell.
'
```

## Join and final gates

All 16 subsets of K467, K408, K213 and K479 applied independently in original order to v1.0.3-alpha using a private temporary index. All passed `git diff --cached --check`. The full selection compared equal to HEAD. K644 has no changes. K408's four pairs travel together, with the shared clock harness in its first pair.

To repeat, use a new pathname for the throwaway index in the worktree.

```sh
set -eu
export GIT_INDEX_FILE="/Users/mike/Documents/Codex/2026-12-29/commits-by-row-one-commit-holds/work/astra111/row-index"
python3 - <<'PY'
import subprocess, itertools
def git(*a,**kw):return subprocess.check_output(['git',*a],**kw)
rows=[467,408,213,479]
commits=git('log','--reverse','--format=%H %s','v1.0.3-alpha..HEAD').decode().splitlines()
for use in itertools.product([0,1],repeat=len(rows)):
    chosen=[row for row,on in zip(rows,use) if on]
    git('read-tree','v1.0.3-alpha')
    for line in commits:
        sha,k=line.split(' ',1)
        if int(k.split(':')[0][1:]) in chosen:
            patch=git('diff','--binary',sha+'^',sha)
            git('apply','--cached','--whitespace=error','-',input=patch)
    git('diff','--cached','--check')
    if all(use):git('diff','--cached','--quiet','HEAD')
    print('apply PASS',chosen)
PY
```

## Same-host comparison

fcstor006 x86_64, TCP test environment, once each on cb0b11071875 and d9c442c5e4af. PASS for the comparison. scripts/test_compare.py found 975 commands on the base and 980 on the branch, 10 identical NOTRUN results, no extra failures, no unexplained difference. All four K408 units and the K213 wrapper test passed on Linux. A separate skipped build check requires a Git checkout. The trees came from send-src.sh.

Retained on fcstor006 under `/data1/10/astra111-gate` with mounts under `/tmp/efs/mounts/astra111-gate`. The source, tmp and store top directories and remaining store directories are

- `/data1/10/astra111-gate/base/src`
- `/data1/10/astra111-gate/base/tmp`
- `/data1/10/astra111-gate/base/stores`
- `/tmp/efs/mounts/astra111-gate/base/tmp`
- `/data1/10/astra111-gate/base/stores/k90-0r0ml9e8`
- `/data1/10/astra111-gate/base/stores/k102-l8igfwmi`
- `/data1/10/astra111-gate/base/stores/room-shlztf2q`
- `/data1/10/astra111-gate/branch/src`
- `/data1/10/astra111-gate/branch/tmp`
- `/data1/10/astra111-gate/branch/stores`
- `/tmp/efs/mounts/astra111-gate/branch/tmp`
- `/data1/10/astra111-gate/branch/stores/k90-wje_25yc`
- `/data1/10/astra111-gate/branch/stores/k102-2j2ypief`
- `/data1/10/astra111-gate/branch/stores/room-v46ua9ae`

Use the common screen setup with id d9c442c5e4af and both source refs already sent, **replacing** the single-tree unpack step with this block.

```sh
ss -ltn > "$root/ports"
if grep -Eq ':252[0-9][0-9]\s' "$root/ports"; then echo 'NOTRUN occupied ports'; exit 2; fi
test -r /dev/fuse && test -w /dev/fuse && command -v fusermount3 || { echo "NOTRUN /dev/fuse or fusermount3"; exit 2; }
mkdir -p /tmp/efs/mounts && mkdir "$mnt"
test -w "$root" && test -w "$mnt" && test "$(readlink -f "$mnt")" = "$mnt" || exit 2
for arm in base branch; do
  if [ "$arm" = base ]; then
    export EFS_GIT_ID=cb0b11071875 EFS_GIT_BRANCH=base
  else
    export EFS_GIT_ID="$id" EFS_GIT_BRANCH=astra/111
  fi
  export EFS_GIT_DESCRIBE="$EFS_GIT_ID" TMPDIR="$root/$arm/tmp" EFS_STORE_ROOT="$root/$arm/stores"
  mkdir -p "$root/$arm/src" "$TMPDIR" "$EFS_STORE_ROOT"
  git -C ~/orcd/scratch/efs/efs-src.git archive "src/$EFS_GIT_ID-tree" | tar -x -C "$root/$arm/src"
  cd "$root/$arm/src"
  echo "$arm $EFS_GIT_ID $(date -u)"
  PYTHONPATH=tests python3 -c 'import os,store_root as s; from pathlib import Path; print(s.store_root(),s.mount_path(Path(os.environ["TMPDIR"])));assert str(s.mount_path(Path(os.environ["TMPDIR"]))).startswith(os.environ["mnt"]+"/")'
  if make -j8 test-bins > "$root/$arm/build.log" 2>&1; then
    rc=0
    make -i test > "$root/$arm.test" 2>&1 || rc=$?
    echo "make -i test exit $rc $(date -u)"
    grep -E 'Error [0-9]+ \(ignored\)|^NOTRUN|^SKIP[: ]|kept store /data1/' "$root/$arm.test" | tail -35 || true
    grep -E '^python3 tests/test_(k408_|k213_)|^bound=[0-9]+ ms forward=|^whole driver:' "$root/$arm.test" || true
    tail -3 "$root/$arm.test"
    find "$EFS_STORE_ROOT" -mindepth 1 -maxdepth 1 -type d -print
  else
    echo "NOTRUN $arm test-bins failed"
    tail -10 "$root/$arm/build.log"
  fi
done
python3 scripts/test_compare.py "$root/base.test" "$root/branch.test" --host fcstor006
```

## POSIX suites

fcstor005 x86_64, d9c442c5e4af, one execution per transport. Three loopback members, two private mounts. Both qualify invocations exited 0. The opening and closing build identity gates passed. Q3R's member and mount log check with candidate_run.cell_unshown found no missing RDMA evidence on mlx5_2 at 172.16.223.59. Durability stopped and started the private client normally. A read-only inspection of the two retained results confirmed the skip reason and no remaining private mounts.

| Suite | Q3T TCP | Q3R RDMA |
|---|---|---|
| Core | 218 PASS | 218 PASS |
| Extras | 5 PASS, 1 SKIP | 5 PASS, 1 SKIP |
| Two clients | 72 PASS | 72 PASS |
| Durability | 27 PASS | 27 PASS |

Retained top directories on fcstor005 are `/data1/10/astra111-posix`, `/data1/10/astra111-posix/src`, `/data1/10/astra111-posix/tools`, `/tmp/efs/mounts/astra111-posix`. The work, result, store and mount paths are

- `/data1/10/astra111-posix/q3t/w`
- `/data1/10/astra111-posix/q3t/o`
- `/data1/10/astra111-posix/q3t/w/tmp`
- `/data1/10/astra111-posix/q3t/w/loopback/n1`
- `/data1/10/astra111-posix/q3t/w/loopback/n2`
- `/data1/10/astra111-posix/q3t/w/loopback/n3`
- `/tmp/efs/mounts/astra111-posix/q3t/w/loopback/mnt-a`
- `/tmp/efs/mounts/astra111-posix/q3t/w/loopback/mnt-b`
- `/data1/10/astra111-posix/q3r/w`
- `/data1/10/astra111-posix/q3r/o`
- `/data1/10/astra111-posix/q3r/w/tmp`
- `/data1/10/astra111-posix/q3r/w/loopback/n1`
- `/data1/10/astra111-posix/q3r/w/loopback/n2`
- `/data1/10/astra111-posix/q3r/w/loopback/n3`
- `/tmp/efs/mounts/astra111-posix/q3r/w/loopback/mnt-a`
- `/tmp/efs/mounts/astra111-posix/q3r/w/loopback/mnt-b`

After the common unpack in a fresh screen, use the following. The local command wrapper prevents a lazy unmount fallback. Read the SKIP rows in each posix-extras/results.tsv too.

```sh
make -j8 all efsd efs-fuse efs-mgmt tests/faults/efsd > "$root/build.log" 2>&1 || { tail -14 "$root/build.log"; exit 2; }
ss -ltn > "$root/ports"
if grep -Eq ':252[0-9][0-9]\s' "$root/ports"; then echo 'NOTRUN occupied ports'; exit 2; fi
test -r /dev/fuse && test -w /dev/fuse && command -v fusermount3 || { echo "NOTRUN /dev/fuse or fusermount3"; exit 2; }
mkdir -p /tmp/efs/mounts && mkdir "$mnt"
test -w "$root" && test -w "$mnt" && test "$(readlink -f "$mnt")" = "$mnt" || exit 2
PYTHONPATH=tests python3 -c 'import os,store_root as s; from pathlib import Path; print(s.store_root(),s.mount_path(Path(os.environ["TMPDIR"])));assert str(s.mount_path(Path(os.environ["TMPDIR"])))==os.environ["mnt"]'
mkdir "$root/tools"
printf '%s\n' '#!/bin/bash' 'case "$1" in -uz|-zu|-z) echo "NOTRUN lazy unmount" >&2; exit 1;; esac' 'exec /usr/bin/fusermount3 "$@"' > "$root/tools/fusermount3"
chmod 750 "$root/tools/fusermount3"
export PATH="$root/tools:$PATH"
for q in q3t q3r; do
  if [ "$q" = q3t ]; then
    export EFS_TRANSPORT=tcp
    set -- --port-base 25200 --private-port-base 25210
  else
    export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
    set -- --port-base 25250 --private-port-base 25260 --rdma-dev mlx5_2 --rdma-ip 172.16.223.59
  fi
  rc=0
  echo "$q begin $(date -u)"
  python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate "$id" --work "$root/$q/w" --out "$root/$q/o" --keep-work --allow remount --gates identity,posix-core,posix-extras,posix-2client,posix-durability "$@" > "$root/$q.log" 2>&1 || rc=$?
  echo "$q exit=$rc $(date -u)"
  tail -10 "$root/$q.log" |cut -c1-220
  PYTHONPATH=scripts python3 - "$root" "$q" <<'PY'
import sys, json
from pathlib import Path
from candidate_run import cell_unshown
d, q = Path(sys.argv[1]), sys.argv[2]
why=cell_unshown(d, 'Q3R', 'mlx5_2') if q=='q3r' else lambda g:''
for p in sorted((d/q/'o/gates').glob('*/result.json')):
    data=json.loads(p.read_text())
    g=p.parent.name
    print(q,g,data.get('verdict'),str(data.get('reason'))[:200],data.get('fixture',{}).get('cases'),why(g) or 'transport OK')
for p in sorted((d/q/'o/gates').rglob('*.tsv')):
    for line in p.read_text(errors='replace').splitlines():
        if 'NOTRUN' in line or 'FAIL' in line:
            print(p.name,line[:140])
if (d/q/'o/cluster.json').exists():
    cfg=json.loads((d/q/'o/cluster.json').read_text())
    print('mounts', [x['path'] for x in cfg['mounts']])
    print('nodes', [(x.get('root'),x.get('store')) for x in cfg['nodes']])
PY
done
```

1.0.11 would contain the five Linux monotonic wait changes, the K122 whole-chunk test correction and two manual red cases. K467 remains unfixed because the extracted K167 harness is outside scope. K479 needs a metadata decision and K644 was below 5%. No live silent damage, actual wall-clock step, lost-round streak instrumentation or K644 repair comparison was run. Both POSIX transports passed apart from the mmap exclusion, and the same ten environment exclusions remained in both make runs. All astra-111 holds are released. The worktree is clean at d9c442c5e4af with no join or push.
