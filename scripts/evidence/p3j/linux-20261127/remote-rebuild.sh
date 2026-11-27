#!/bin/bash
set -u
R="$HOME/efs-p3j-live-20261127-bc6c8c0bc"
A="$HOME/efs-artifacts/p3j-live-20261127-bc6c8c0bc"
trap 'rc=$?; printf "%s\n" "$rc" > "$A/rebuild-v2.exit"' EXIT
exec >"$A/rebuild-v2.log" 2>&1
cd "$R/private" || exit 2
mkdir "$A/capture-v2"
BTIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '%s\n' "$BTIME" > "$A/build-v2-time.txt"
timeout 600 make -j2 efsd EFS_GIT_ID=bc6c8c0bc3e6-p3j EFS_GIT_DESCRIBE=p3j-linux-bc6c8c0bc3e6 EFS_GIT_BRANCH=p3j-private-leader-producer "EFS_BUILD_TIME=$BTIME" "EXTRA_DEFS=-DEFS_PRIVATE_P3J_OUTPUT='\"$A/capture-v2/leader\"'" >"$A/build-private-v2.log" 2>&1
rc=$?;echo "$rc" >"$A/build-private-v2.exit";[ "$rc" -eq 0 ] || exit 3
sha256sum efsd >"$A/private-v2-SHA256SUMS"
cd "$R/source" || exit 4
python3 scripts/evidence/k170-linux/mounted.py --tree "$R/private" --root "$R/runs" --out "$A/mounted" --tag instrumented-v2 --port 19370 --writers 2 --blocks 1 >"$A/mounted-private-v2.log" 2>&1
rc=$?;echo "$rc" >"$A/mounted-private-v2.exit"
for f in "$A"/capture-v2/leader.*.jsonl; do
 [ -f "$f" ] || continue
 python3 scripts/evidence/p3j/private/reduce.py "$f" --manifest "$R/private/p3j-source.json" >"$f.summary.json" 2>"$f.reduce.stderr"
 echo $? >"$f.reduce.exit"
done
ps -eo user,pid,etime,args >"$A/v2-postflight-processes.txt"
findmnt -rn >"$A/v2-postflight-mounts.txt"
exit "$rc"
