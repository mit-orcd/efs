#!/bin/bash
# phases.sh WORK TEST_COMMAND...: run daemon tests of a built tree together, each
# in private network and mount namespaces (no host ports), every line stamped with
# seconds since its start, to WORK/phases/. The private mount namespace lets
# libfuse mount there (as namespace root); nothing is visible on the host.
W=$(cd "$1" && pwd) || exit 2; shift
cd "$W/tree" || exit 2
mkdir -p "$W/phases"
stamp='import sys,time; t=time.monotonic()
for l in sys.stdin: print("%7.1f %s" % (time.monotonic()-t, l.rstrip()[:200]), flush=True)'
i=0
for c in "$@"; do
    i=$((i+1)); n=$(echo "$c" | grep -o 'test_[a-z0-9_]*\|posix_[a-z]*' | head -1)-$i; mkdir -p "$W/tmp/$n"
    ( echo "$c"; start=$(date +%s)
      TMPDIR="$W/tmp/$n" PYTHONUNBUFFERED=1 unshare -rnm sh -c "ip link set lo up && exec timeout 400 env $c" 2>&1 | python3 -c "$stamp"
      echo "exit ${PIPESTATUS[0]} wall $(( $(date +%s) - start ))s" ) > "$W/phases/$n.log" &
done
wait
echo done > "$W/phases/done"
