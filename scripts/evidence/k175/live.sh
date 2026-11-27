#!/bin/sh
# K175: one live test of a tree under the fault assertion, capped. usage (on the host): live.sh TREE OUT NAME [ARGS]
# NAME is tests/test_NAME.py. Beside this script: run.py. Prints one line: rc, seconds, and how many member logs
# the assertion check read, in how many files it fired, and compiled=0 if the daemon had no assertion (a test that
# never calls stop_all shows 0 read).
set -u
tree=$1 out=$2 name=$3 here=$(cd "$(dirname "$0")" && pwd)
shift 3
label=$name$(printf -- '-%s' "$@" | sed 's/-$//')
busy=$(pgrep -a efsd; ss -ltn | grep -E ':(17|189)[0-9]{2,3} '; grep ' fuse\.efs' /proc/mounts)
if [ -n "$busy" ]; then printf 'host not idle, not running:\n%s\n' "$busy"; exit 3; fi
mkdir -p "$out" "$here/tmp/$label" || exit 2
cd "$tree" || exit 2
t0=$(date +%s)
TMPDIR="$here/tmp/$label" timeout -k 20 260 python3 "$here/run.py" "tests/test_$name.py" "$@" > "$out/$label.txt" 2>&1
rc=$?
echo "$label rc $rc s $(( $(date +%s) - t0 )) logs $(grep -c '^K175-LOG' "$out/$label.txt") fired \
$(grep -rlI 'coordinator asked inside a KV read section' "$out/$label.txt" "$here/tmp/$label" | wc -l) \
notrun $(grep -c NOTRUN "$out/$label.txt") compiled $(grep -c 'assertion_compiled=True' "$out/$label.txt")" | tee -a "$out/summary.txt"
left=$(pgrep -af "$here/tmp/$label/"); mnt=$(awk -v d="$here/tmp/$label/" 'index($2, d) == 1 {print $2}' /proc/mounts)
if [ -n "$left$mnt" ]; then echo "leftovers: $left $mnt" | tee -a "$out/summary.txt"
elif [ $rc = 0 ]; then rm -rf "$here/tmp/$label"; fi
