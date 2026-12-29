#!/bin/bash
# K549: the same built trees at the same path on every host, on its data slot, for hosts.sh and typed.sh when the shared
# scratch cannot take trees. Run on the Mac, holds taken first:  trees.sh NAME NEW_SHA OLD_SHA HOST...
# Makes /data1/05/NAME/{old,new} (old also builds tests/faults/efsd; OLD_SHA sent with send-src.sh). Removes nothing.
set -u
[ $# -ge 4 ] || { echo "usage: trees.sh NAME NEW_SHA OLD_SHA HOST..." >&2; exit 2; }
D=/data1/05/$1 NAME=$1
NEW=$(git rev-parse --verify "$2^{commit}") && OLD=$(git rev-parse --verify "$3^{commit}") || exit 2   # the sent refs carry 12 digits
shift 3
ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd
# A commit the shared source repository does not hold goes to each host as a bundle of its difference from the nearest tree
# there, so a send needs no room on the shared disk (the same choice of base as coord-scripts/send-src.sh).
BUNDLE=; BASE=
heads=$(GIT_SSH=$ORCD GIT_SSH_VARIANT=simple git ls-remote --heads fcstor008:orcd/scratch/efs/efs-src.git 'refs/heads/src/*')
[ -n "$heads" ] || { echo "STOP the shared source repository did not answer" >&2; exit 1; }
if ! grep -q -e "^$NEW" -e "refs/heads/src/${NEW:0:12}-tree\$" <<<"$heads"; then
  t=$(git rev-parse "$NEW^{tree}"); min=
  for c in $(cut -f1 <<<"$heads" | git cat-file --batch-check='%(objectname) %(objecttype)' | awk '$2=="commit"{print $1}' |
             git rev-list --no-walk=sorted --stdin | sed -n 1,25p); do
    n=$(git diff-tree -r --name-only "$c" "$t" | wc -l | tr -d ' ')
    [ -z "$min" ] || [ "$n" -lt "$min" ] && { min=$n; BASE=$c; }
  done
  [ -n "$BASE" ] || { echo "STOP no commit of the shared repository is known here" >&2; exit 1; }
  BUNDLE=$(mktemp); git update-ref refs/k549/$NAME "$(git commit-tree "$t" -p "$BASE" -m "tree of $NEW")"
  git bundle create -q "$BUNDLE" refs/k549/$NAME "^$BASE"; rc=$?
  git update-ref -d refs/k549/$NAME
  [ $rc = 0 ] || { echo "STOP bundle" >&2; exit 1; }
  echo "$NEW is not in the shared repository: bundle of $(wc -c < "$BUNDLE" | tr -d ' ') bytes on base ${BASE:0:12}"
fi

for h in "$@"; do
  if [ -n "$BUNDLE" ]; then
    "$ORCD" "$h" "mountpoint -q /data1/05 && mkdir $D && cat > $D/src.bundle" < "$BUNDLE" || { echo "STOP bundle to $h"; exit 1; }
  else
    "$ORCD" "$h" "mountpoint -q /data1/05 && mkdir $D" < /dev/null || { echo "STOP $h"; exit 1; }
  fi
  "$ORCD" "$h" "mountpoint -q /data1/05 && test -w /data1/05 && cat > $D/build.sh && screen -dmS $NAME bash -c 'bash $D/build.sh > $D/build.out 2>&1'" <<EOS || { echo "STOP $h"; exit 1; }
G=\$HOME/orcd/scratch/efs/efs-src.git
F=\$HOME/efs/libfuse/3.18.3; export LD_LIBRARY_PATH=\$F/lib PATH=\$F/bin:\$PATH
tree() { c=\$2; git -C \$G cat-file -e "\$c^{commit}" 2>/dev/null || c=src/\${2:0:12}-tree
  mkdir $D/\$1 && git -C \$G archive \$c | tar -x -C $D/\$1; [ -f $D/\$1/Makefile ] || { echo "no source for \$2"; echo built; exit 1; }; }
if [ -f $D/src.bundle ]; then
  git init -q --bare $D/src.git && echo \$G/objects > $D/src.git/objects/info/alternates &&
  git -C $D/src.git update-ref refs/heads/base $BASE && git -C $D/src.git fetch -q $D/src.bundle refs/k549/$NAME:refs/heads/new &&
  mkdir $D/new && git -C $D/src.git archive new | tar -x -C $D/new || { echo "no source from the bundle"; echo built; exit 1; }
else tree new $NEW; fi
tree old $OLD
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
