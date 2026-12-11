#!/bin/bash
# K256 across hosts, run from the Mac: three_hosts.sh <runs per cell> <output.jsonl> [host1 host2 host3]
# Member i runs on host i (a host may be named twice), the mount on host1. For each run, every build in K256_BUILDS
# (trees under ~/build/k256 on the shared home) runs each arm in ARGS order, so drift hits all cells alike.
# K256_NET=rdma|tcp, K256_IF the interface that carries it, K256_STORE the store directory on each host.
ORCD=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
RUNS=$1; OUT=$2; H1=${3:-fcstor003}; H2=${4:-fcstor004}; H3=${5:-fcstor005}
NET=${K256_NET:-rdma}; IF=${K256_IF:-ens10f0np0}; STORE=${K256_STORE:-/data1/02/k256}
on() { "$ORCD" "$@" 2> >(grep -v cargo >&2); }
ip_of() { on $1 "ip -4 -o addr show $IF" | awk '{print $4}' | cut -d/ -f1; }
I1=$(ip_of $H1); I2=$(ip_of $H2); I3=$(ip_of $H3)
DEV=; [ $NET = rdma ] && DEV="--rdma-dev mlx5_0 --rdma-ip $I1"
: > $OUT
for ((r = ${K256_FIRST:-0}; r < ${K256_FIRST:-0} + RUNS; r++)); do
  for b in ${K256_BUILDS:-src}; do
    N="K256_TREE=$b K256_NET=$NET K256_STORE=$STORE K256_ENV='$K256_ENV' bash ~/build/k256/$b/scripts/evidence/k256/node.sh"
    for arm in ${ARMS:-together split}; do
      tag=${TAG:-}$NET-$b-$arm$r
      on $H1 "$N start $tag 1 $I1 $I1" && on $H2 "$N start $tag 2 $I1 $I2" && on $H3 "$N start $tag 3 $I1 $I3" || exit 1
      row=$(on $H1 "cd ~/build/k256/$b && mkdir -p /data1/efs/mounts && W=\$(mktemp -d /data1/efs/mounts/k256.XXXX) && EFS_TRANSPORT=$NET timeout 200 python3 scripts/evidence/k256/create_rate.py --work \$W --attach \$HOME/build/k256/run/$tag --ips $I1,$I2,$I3 $DEV --first-run $r --runs 1 --arms $arm --seconds 8 ${K256_LOAD}; find \$W -depth -type d -empty -delete" | grep '^{')
      on $H1 "$N stop $tag 1"; on $H2 "$N stop $tag 2"; on $H3 "$N stop $tag 3"
      waits=$(on $H1 "python3 ~/build/k256/$b/scripts/evidence/k256/apply_wait.py ~/build/k256/run/$tag")
      [ -n "$row" ] || { echo "no result for $tag; logs kept"; exit 1; }
      python3 -c 'import json,sys; r=json.loads(sys.argv[1]); r["build"]=sys.argv[2]; r["net"]=sys.argv[3]; r["apply_waits"]=json.loads(sys.argv[4]); print(json.dumps(r))' "$row" $b $NET "$waits" >> $OUT
      echo "$NET $b $arm$r files/s=$(python3 -c 'import json,sys; r=json.loads(sys.argv[1]); print(r["files_per_s"], r["leaders"], "asked", r["asked"])' "$row")"
    done
  done
done
python3 "$(dirname $0)/apply_wait.py" --summary $OUT
