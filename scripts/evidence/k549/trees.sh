#!/bin/bash
# K549: the same built trees at the same path on every host, on its data slot, for hosts.sh and typed.sh when the shared
# scratch cannot take trees. Run on the Mac, holds taken first:  trees.sh NAME NEW_SHA OLD_SHA HOST...
# Makes /data1/05/NAME/{old,new} (SHAs sent with send-src.sh; old also builds tests/faults/efsd). Removes nothing.
set -u
[ $# -ge 4 ] || { echo "usage: trees.sh NAME NEW_SHA OLD_SHA HOST..." >&2; exit 2; }
D=/data1/05/$1 NAME=$1
NEW=$(git rev-parse --verify "$2^{commit}") && OLD=$(git rev-parse --verify "$3^{commit}") || exit 2   # the sent refs carry 12 digits
shift 3
ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd
for h in "$@"; do
  "$ORCD" "$h" "mountpoint -q /data1/05 && test -w /data1/05 && mkdir $D && cat > $D/build.sh && screen -dmS $NAME bash -c 'bash $D/build.sh > $D/build.out 2>&1'" <<EOS || { echo "STOP $h"; exit 1; }
G=\$HOME/orcd/scratch/efs/efs-src.git
F=\$HOME/efs/libfuse/3.18.3; export LD_LIBRARY_PATH=\$F/lib PATH=\$F/bin:\$PATH
tree() { c=\$2; git -C \$G cat-file -e "\$c^{commit}" 2>/dev/null || c=src/\${2:0:12}-tree
  mkdir $D/\$1 && git -C \$G archive \$c | tar -x -C $D/\$1; [ -f $D/\$1/Makefile ] || { echo "no source for \$2"; echo built; exit 1; }; }
tree new $NEW; tree old $OLD
( cd $D/new && nice make -j16 all > $D/build-new.log 2>&1 ); echo build-new rc=\$?
( cd $D/old && nice make -j16 all tests/faults/efsd > $D/build-old.log 2>&1 ); echo build-old rc=\$?
echo built
EOS
done
for h in "$@"; do
  for i in $(seq 90); do o=$("$ORCD" "$h" "cat $D/build.out" < /dev/null); grep -q '^built' <<<"$o" && break; sleep 10; done
  echo "$h: $(tr '\n' ' ' <<<"$o") efsd $("$ORCD" "$h" "sha256sum $D/old/efsd $D/new/efsd | cut -c1-12 | tr '\n' ' '" < /dev/null)"
  grep -q 'build-new rc=0' <<<"$o" && grep -q 'build-old rc=0' <<<"$o" || { echo "STOP build on $h"; exit 1; }
done
