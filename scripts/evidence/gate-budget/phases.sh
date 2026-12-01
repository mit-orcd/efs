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
trap 'kill $(jobs -p) 2>/dev/null' EXIT   # each namespace dies with its background shell
i=0
for c in "$@"; do
    i=$((i+1)); n=$(echo "$c" | grep -o 'test_[a-z0-9_]*\|posix_[a-z]*' | head -1)-$i; mkdir -p "$W/tmp/$n"
    ( echo "$c"; start=$(date +%s)
      TMPDIR="$W/tmp/$n" PYTHONUNBUFFERED=1 setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c "ip link set lo up && timeout 400 env $c; exit \$?" 2>&1 | python3 -c "$stamp"
      echo "exit ${PIPESTATUS[0]} wall $(( $(date +%s) - start ))s" ) > "$W/phases/$n.log" &
done
wait
echo done > "$W/phases/done"
