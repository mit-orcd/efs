# usage: [ROUNDS=..] [SIZES=..] [MODES=..] [NEW_AT=MIB] bash rates.sh STORE_ROOT ARM=SRC...   (every tree is built here, on this host; the arm
# order is reversed every other round)
# prints RATE lines under "== arm size round" headers; summarise with rates_sum.py
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd); H=$(hostname -s); W=~/orcd/scratch/efs
export EFS_STORE_ROOT=$1 TMPDIR=$1/tmp; mkdir -p $TMPDIR; shift
arms=""; back=""
for a in "$@"; do
  arm=${a%%=*}; src=${a#*=}; arms="$arms $arm"; back="$arm $back"; t=$(mktemp -d $W/k474-rates-$H-$arm.XXXX); declare T_$arm=$t
  # tracked files only: the list shipped with the source tree, so no object built on another host is reused
  tar -C $src -cf - -T $src/.k474-files | tar -C $t -xf -
  ( cd $t && make -j16 > ../k474-rates-$H-$arm.build 2>&1 )
  echo "built $arm on $H from $src"
done
for r in $(seq ${ROUNDS:-5}); do for mib in ${SIZES:-64 96 112 128 144 192}; do
  [ $((r % 2)) = 1 ] && order="$arms" || order="$back"
  for arm in $order; do
  m=${MODES:-rand1 rand512 rand4k}; [ $mib = 64 ] && m="$m seq1m seqnew4k many4k"
  [ "$mib" = "${NEW_AT:-}" ] && m="$m seqnew4k"
  echo "== $arm $mib r$r load=$(cut -d' ' -f1 /proc/loadavg)"
  K474_MIB=$mib timeout 900 python3 $here/rates.py $(eval echo \$T_$arm) $m 2>&1 | grep -E "^RATE|^DIAG|Error|assert" || echo FAILED
done; done; done
echo RATESDONE
