#!/bin/bash
# One soak run on the test host, started inside screen:
#   screen -dmS s8-NAME bash run.sh NAME SHA INTERVAL [soak.py args...]
# Source tree in ~/efs-s8/src (git archive SHA), already built. Stores and
# mounts go to ~/efs-s8/NAME/w, results to ~/efs-artifacts/s8-20261127/NAME.
set -u
name=$1 sha=$2 interval=$3
shift 3
S=$HOME/efs-s8 A=$HOME/efs-artifacts/s8-20261127/$name
mkdir -p "$S/$name" "$S/tmp"
mkdir "$A" || exit 1
export TMPDIR=$S/tmp
{
    date -u +%FT%TZ
    echo "--- efsd"; pgrep -a efsd
    echo "--- ports 19820-19826"; ss -ltn | grep -E ':1982[0-6]\b'
    echo "--- efs mounts"; grep -E 'fuse.*efs|efs.*fuse' /proc/mounts
    echo "--- load"; cat /proc/loadavg; df -Pk "$HOME"
} > "$A/preflight.txt" 2>&1
if pgrep efsd >/dev/null || ss -ltn | grep -qE ':1982[0-6]\b'; then
    echo "preflight refused: efsd running or port taken" > "$A/console.log"
    echo 99 > "$A/rc"
    exit 99
fi
cd "$S/src" || exit 1
bash "$(dirname "$(readlink -f "$0")")/sample.sh" "$S/$name/w" "$A/rc" "$interval" > "$A/samples.txt" 2>&1 &
echo "python3 scripts/soak.py --work $S/$name/w --out $A/out --source $sha $*" > "$A/command.txt"
date -u +%FT%TZ > "$A/start"
python3 scripts/soak.py --work "$S/$name/w" --out "$A/out" --source "$sha" "$@" > "$A/console.log" 2>&1 &
echo $! > "$A/pid"
wait $!
rc=$?
date -u +%FT%TZ > "$A/end"
echo $rc > "$A/rc"
wait
