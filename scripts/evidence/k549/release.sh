#!/bin/bash
# K549, the release run's upgrade part on separate hosts, one command per part. Run on the Mac, in the repository:
#   release.sh hosts SESSION_ID RELEASE_SHA MOUNT S1 S2 S3   files.py's cells, killed and clean stop, TCP and RDMA
#   release.sh typed SESSION_ID RELEASE_SHA MOUNT S1 S2 S3   the notes' steps with server.sh and client.sh, auto and TCP
# MOUNT: fcstor003 to 006. S1 S2 S3: servers. RELEASE_SHA: all 40 digits. Takes and releases the holds itself. Writes
# nothing on ~/orcd/scratch (it reads the shared source repository there); step files and member logs go to ~/efs/<run>,
# trees and stores to /data1/05/<run>. The release tree is built as it is; only files.py, agent.py and remote.py are
# copied into it from this checkout, since the release does not carry them. Removes nothing.
# The last line is `K549 RELEASE <part> <sha>: PASS|FAIL|NOTRUN`, and the exit code 0, 1 or 2.
set -u
[ $# -eq 7 ] && { [ "$1" = hosts ] || [ "$1" = typed ]; } || { echo "usage: release.sh hosts|typed SESSION_ID RELEASE_SHA MOUNT S1 S2 S3" >&2; exit 2; }
PART=$1 ID=$2 SHA=$3; shift 3; M=$1; ALL="$*"
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "release.sh: '$SHA' is not a full 40-digit commit id" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd); cd "$HERE/../../.." || exit 2
git cat-file -e "$SHA^{commit}" 2>/dev/null || { echo "release.sh: no commit $SHA here" >&2; exit 2; }
OLD=156e831bb7bd
CO=/Users/mike/git/efs/.claude/coord-scripts
RUN=k549-${SHA:0:10}-${PART:0:1}-$(date +%H%M)
D=/data1/05/$RUN-t
OUT=$(mktemp -d)
sh1() { "$CO/orcd" "$1" "$2" < /dev/null; }
end() { echo "K549 RELEASE $PART $SHA: $1 (driver output: $OUT)"; case $1 in PASS) exit 0;; FAIL) exit 1;; *) exit 2;; esac; }
release() {
  for h in $ALL; do curl -sS -H 'Content-Type: application/json' -d "{\"session_id\":\"${ID:0:14}\",\"host\":\"$h\"}" http://127.0.0.1:8765/api/release > /dev/null && echo "released $h"; done
}
trap release EXIT
for h in $ALL; do "$CO/checkout.sh" "${ID:0:14}" "1.0.2 K549 release run" "upgrade from 1.0.1, $PART, ${SHA:0:12}" "$h" cluster > "$OUT/checkout-$h.json" || { grep -E '"error"|REFUSED' "$OUT/checkout-$h.json"; end NOTRUN; }; done
echo "=== run $RUN, scripts of $(git rev-parse HEAD), trees $D"
bash "$HERE/trees.sh" "$RUN-t" "$SHA" "$OLD" $ALL | tee "$OUT/trees.log"
[ "${PIPESTATUS[0]}" = 0 ] || end NOTRUN
for h in $ALL; do
  for f in files.py agent.py remote.py; do
    "$CO/orcd" "$h" "mkdir -p $D/new/scripts/evidence/k549 && cat > $D/new/scripts/evidence/k549/$f" < "$HERE/$f" || end NOTRUN
  done
done

if [ $PART = hosts ]; then
  K549_B='$HOME/efs' K549_TREES=$D K549_RUN=$RUN bash "$HERE/hosts.sh" "$SHA" "$OLD" $ALL | tee "$OUT/hosts.log"
  sh1 "$M" "cd \$HOME/efs/$RUN/c && for f in *.log; do echo \"\$f: \$(grep -cE '^CELL .*: PASS' \$f) PASS; \$(grep -E '^failed cells' \$f); \$(tail -1 \$f | cut -c1-6); sha256 \$(sha256sum \$f | cut -c1-64)\"; grep -E '^CELL .*(FAIL|NOTRUN)|packer quiet|^transport' \$f | cut -c1-200; done" | tee "$OUT/cells.log"
  grep -qE '^CELL .*: FAIL' "$OUT/cells.log" && end FAIL
  [ "$(grep -cE '^(tcp|rdma)-(killed|clean) rc=0$' "$OUT/hosts.log")" = 4 ] && grep -q '^mounts left: 0' "$OUT/hosts.log" && end PASS
  # no cell failed: a case that stopped with 1.0.2 running (and is not NOTRUN) is a failure, one that never got there is not
  grep -q 'NOTRUN' "$OUT/cells.log" && end NOTRUN
  sh1 "$M" "grep -l -- '^--- 1.0.2 binaries' \$HOME/efs/$RUN/c/*.log | xargs -r grep -L '^DONE'" | grep -q . && end FAIL
  end NOTRUN
fi

verdict=PASS
for tr in auto tcp; do
  log=$OUT/typed-$tr.log
  K549_B='$HOME/efs' bash "$HERE/typed.sh" "$RUN-$tr" "$D" $ALL $([ $tr = tcp ] && echo tcp) > "$log" 2>&1
  grep -E '^!!!|^CHECK|^STOP|^=== (members|end)|efs-fuse: transport' "$log" | cut -c1-200
  if grep -q '^CHECK FAIL' "$log"; then verdict=FAIL
  elif [ "$(grep -c '^CHECK PASS' "$log")" != 2 ] || grep -qE '^(!!!|STOP)' "$log" || ! grep -q '^=== end; mounts left: 0' "$log"; then
    [ $verdict = FAIL ] || verdict=NOTRUN; fi
  # the command screens of typed.sh stay 20 minutes; end them, then keep the transcript beside the trees
  for h in $ALL; do sh1 "$h" "for p in \$(screen -ls | sed -n 's/^[[:space:]]*\\([0-9]*\\)\\.$RUN-$tr-.*/\\1/p'); do kill \$p; done"; done
  "$CO/orcd" "$M" "cat > $D/typed-$tr.log; echo \"$D/typed-$tr.log on $M sha256 \$(sha256sum $D/typed-$tr.log | cut -c1-64)\"" < "$log"
done
end $verdict
