#!/bin/bash
# K256 on one host over loopback TCP, three members and the mount: devel and fix alternating, each run both leader
# placements. one_host.sh <runs per cell> <output.jsonl>. Trees ~/build/k256/{devel,fix}; stores under
# /data1/efs/runs/k256-s, mounts under /data1/efs/mounts/k256-s (both removed run by run).
B=$HOME/build/k256; OUT=$2; : > $OUT
for ((r = 0; r < $1; r++)); do
  for b in devel fix; do
    S=/data1/efs/runs/k256-s/$b$r; W=/data1/efs/mounts/k256-s/$b$r; mkdir -p $S $W
    rows=$(cd $B/$b && EFS_STORE_ROOT=$S timeout 300 python3 scripts/evidence/k256/create_rate.py --work $W \
             --first-run $r --runs 1 --seconds 8 | grep '^{')
    [ $(printf '%s\n' "$rows" | grep -c files_per_s) = 2 ] || { echo "no result for $b run $r; kept $S $W"; exit 1; }
    printf '%s\n' "$rows" | python3 -c '
import json, subprocess, sys
for line in sys.stdin:
    r = json.loads(line)
    r.update(build=sys.argv[1], net="tcp", apply_waits=json.loads(subprocess.check_output([sys.executable, sys.argv[2], r["logs"]])))
    print(json.dumps(r))
    print(r["build"], r["arm"], r["run"], "files/s", r["files_per_s"], "leaders", r["leaders"], "asked", r["asked"], file=sys.stderr)
' $b $B/fix/scripts/evidence/k256/apply_wait.py >> $OUT
    $HOME/bin/edelete --force --delete $S > /dev/null; $HOME/bin/edelete --force --delete $W > /dev/null
  done
done
python3 $B/fix/scripts/evidence/k256/apply_wait.py --summary $OUT
echo SERIES-DONE
