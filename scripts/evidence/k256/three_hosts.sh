#!/bin/bash
# K256 on three hosts over RDMA, run from the Mac: three_hosts.sh <runs per arm> <output.jsonl> [host1 host2 host3]
# Members on the three hosts (own NVMe each), the mount on host1. Needs the tree built in ~/build/k256/src there
# (shared home) and the ORCD helper in $ORCD.
ORCD=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
RUNS=$1; OUT=$2; H1=${3:-fcstor003}; H2=${4:-fcstor004}; H3=${5:-fcstor005}
on() { "$ORCD" "$@" 2> >(grep -v cargo >&2); }
ip_of() { on $1 'ip -4 -o addr show ens10f0np0' | awk '{print $4}' | cut -d/ -f1; }
I1=$(ip_of $H1); I2=$(ip_of $H2); I3=$(ip_of $H3)
N="K256_TREE=${K256_TREE:-src} K256_ENV='$K256_ENV' bash ~/build/k256/src/scripts/evidence/k256/node.sh"
: > $OUT
for ((r = 0; r < RUNS; r++)); do
  for arm in ${ARMS:-together split}; do
    tag=${TAG:-}$arm$r
    on $H1 "$N start $tag 1 $I1 $I1" && on $H2 "$N start $tag 2 $I1 $I2" && on $H3 "$N start $tag 3 $I1 $I3" || exit 1
    on $H1 "cd ~/build/k256/src && W=\$(mktemp -d /data1/efs/mounts/k256.XXXX) && EFS_TRANSPORT=rdma timeout 200 python3 scripts/evidence/k256/create_rate.py --work \$W --attach \$HOME/build/k256/run/$tag --ips $I1,$I2,$I3 --rdma-dev mlx5_0 --rdma-ip $I1 --first-run $r --runs 1 --arms $arm --seconds 8; find \$W -depth -type d -empty -delete" | grep '^{' | tee -a $OUT | cut -c1-170
    on $H1 "$N stop $tag 1"; on $H2 "$N stop $tag 2"; on $H3 "$N stop $tag 3"
  done
done
python3 - $OUT <<'PY'
import json, statistics, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
s = {}
for arm in sorted({x['arm'] for x in rows}):
    v = [x['files_per_s'] for x in rows if x['arm'] == arm and x['leaders'] == x['asked']]
    s[arm] = {'n': len(v), 'median': statistics.median(v), 'min': min(v), 'max': max(v)}
if len(s) == 2:
    s['together/split'] = round(s['together']['median'] / s['split']['median'], 2)
print('SUMMARY', json.dumps(s))
PY
