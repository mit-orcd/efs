#!/bin/bash
# K256: bytes the three members' stores write per created file, fix vs devel, alternating, same single-mount create
# load as one_host.sh. In screen: bytes_per_file.sh <pairs> OUT.txt. Bytes are the members' iostats put+wdisk counters,
# last line minus first line of each member log; files = files_per_s * took of the row.
B=$HOME/build/k256; OUT=$2; : > $OUT
for ((r = 0; r < $1; r++)); do for b in fix devel; do
  S=/data1/efs/runs/k256-b/$b$r; W=/data1/efs/mounts/k256-b/$b$r; mkdir -p $S $W
  row=$(cd $B/$b && EFS_STORE_ROOT=$S timeout 300 python3 scripts/evidence/k256/create_rate.py --work $W --first-run $r --runs 1 \
          --seconds 25 --arms together | grep '^{')
  python3 - "$b" "$r" "$row" >> $OUT <<'PY'
import json, re, sys, glob
b, r, row = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
files = row["files_per_s"] * row["took"]
tot = {"put": 0, "wdisk": 0}
for f in glob.glob(row["logs"] + "/n*.log"):
    v = [re.search(r"put ops=\d+ bytes=(\d+).* wdisk ops=\d+ bytes=(\d+)", l) for l in open(f, errors="replace") if "iostats:" in l]
    v = [m for m in v if m]
    if len(v) > 1:
        tot["put"] += int(v[-1][1]) - int(v[0][1]); tot["wdisk"] += int(v[-1][2]) - int(v[0][2])
print(b, r, "files/s", row["files_per_s"], "files", round(files), "put B/file", round(tot["put"] / files), "wdisk B/file", round(tot["wdisk"] / files))
PY
  $HOME/bin/edelete --force --delete $S > /dev/null; $HOME/bin/edelete --force --delete $W > /dev/null
done; done
echo SERIES-DONE >> $OUT
