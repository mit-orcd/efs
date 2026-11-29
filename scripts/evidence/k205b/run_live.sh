#!/bin/sh
# sh run_live.sh <out dir> <rounds> <built tree>: over rdma every scenario of tests/test_k114_false_cut.py once, then
# <rounds> times tests/test_k106_halt_fsync_live.py over rdma and over tcp (K106_QUOTA=16G), one at a time. One log per
# run under <out dir>; one summary line each on stdout; ends with ALL-DONE. K205B_PORTS (first-last) bounds the
# listeners, EFS_K205B_RM names the tree delete command, K114_KINDS overrides the K114 scenarios. Linux, FUSE, RDMA.
out=$1 rounds=$2 tree=$3
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out/tmp"
for f in efs-fuse tests/faults/efsd; do echo "BUILD $f $(sha256sum "$tree/$f" | cut -c1-12)"; done
one() { # <tag> <transport> <test> [args]
  tag=$1
  shift
  start=$(date +%s)
  TMPDIR="$out/tmp" K106_QUOTA=16G timeout -k 30 400 python3 -u "$here/live_over.py" "$tree" "$@" < /dev/null > "$out/$tag.log" 2>&1
  rc=$?
  echo "LIVE $tag rc=$rc $(($(date +%s) - start))s $(grep -E '^live_over [a-z]' "$out/$tag.log" | sed 's/.*transport=[a-z]* rc=[0-9]* //')"
  grep -E 'PASS|FAIL|Error|longest operation|put-window failures' "$out/$tag.log" | grep -v '^ *raise' | tail -4 | cut -c1-240 | sed 's/^/    /'
}
for k in ${K114_KINDS:-truncate append create chmod utimens xattr flock}; do one "k114-$k-rdma" rdma test_k114_false_cut.py "$k"; done
n=1
while [ "$n" -le "$rounds" ]; do
  for t in rdma tcp; do one "k106halt-$t-$n" "$t" test_k106_halt_fsync_live.py; done
  n=$((n + 1))
done
echo "LISTENERS-END $(ss -ltnH | awk '{print $4}' | grep -cE ":(192[0-9][0-9])\$")"
echo ALL-DONE
