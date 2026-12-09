#!/bin/bash
# The two repeats on one set of hosts: 3 and 4 members alternating (10 GiB write), then 4 KiB random on 3 members.
cd "$(dirname "$0")"
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
export QUOTA=30000000000000 CLIENT=fcstor006
M3="fcstor003 fcstor004 fcstor005" A3="172.16.223.57 172.16.223.58 172.16.223.59"
size() { # size 3|4 spec...
  local n=$1; shift
  if [ $n = 3 ]; then $O fcstor011 '~/k260st/member.sh wipe' >/dev/null 2>&1 || { echo "STOP wipe 011"; exit 1; }; MEMBERS="$M3" ADDRS="$A3" bash all.sh "$@" || exit 1
  else MEMBERS="$M3 fcstor011" ADDRS="$A3 172.16.223.65" bash all.sh "$@" || exit 1; fi; }
if [ "${1:-write}" = write ]; then
  for r in 1 2 3 4 5; do
    v=; [ $r = 1 ] && v=:verify
    o=(32 64); [ $((r % 2)) = 0 ] && o=(64 32)
    for n in 3 4; do
      s=(); for p in "${o[@]}"; do m=plain; [ $p = 64 ] && m=plain64; s+=(W$n-$p-$r:$m$v); done
      size $n "${s[@]}"
    done
  done
else
  export RUNNER=rows.sh ONLY=rand4k
  size 3 K32-1:plain K64-1:plain64 K64-2:plain64 K32-2:plain K32-3:plain K64-3:plain64 K64-4:plain64 K32-4:plain K32-5:plain K64-5:plain64
fi
echo REPEAT DONE
