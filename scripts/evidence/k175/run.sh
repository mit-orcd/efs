#!/bin/sh
# One run on a private host (K175): the AO live gate, or SCRIPT. usage: run.sh WORK TREE LABEL OUT [SCRIPT]
# WORK holds run.py (and stress.py) and the trees WORK/plain, WORK/obs, WORK/fix (obs and fix carry obs_patch.py); the run is capped at 240 s (+20 s kill).
set -u
work=$1 tree=$2 label=$3 out=$4/$3 script=${5:-tests/test_ao_readdir_live.py}
busy=$(pgrep -a efsd; ss -ltn | grep -E ':(17|189)[0-9]{2,3} '; grep ' fuse\.efs' /proc/mounts)
if [ -n "$busy" ]; then printf 'host not idle, not running:\n%s\n' "$busy"; exit 3; fi
mkdir -p "$out" "$work/tmp/$label" || exit 2
echo "load $(cut -d' ' -f1-3 /proc/loadavg) tree $tree script ${script##*/} start $(date -u +%FT%TZ)" > "$out/run.txt"
cd "$work/$tree" || exit 2
case $tree in obs|fix) lat=1 ;; *) lat=0 ;; esac
env TMPDIR="$work/tmp/$label" EFS_RAFT_OBS=1 EFS_WRITE_PROF=1 EFS_READ_PROF=1 K175_SYS="$out/sys.txt" \
    $([ $lat = 1 ] && echo EFS_K175_LAT=1) timeout -k 20 240 python3 "$work/run.py" "$script" > "$out/test.txt" 2>&1
rc=$?
echo "rc $rc end $(date -u +%FT%TZ)" >> "$out/run.txt"
for f in "$work/tmp/$label"/efs-*-live-*; do
    [ -d "$f" ] || continue
    (cd "$f" && grep -H . evidence/*.log) > "$out/capture.txt"
    cp "$f/evidence/result.json" "$out/" 2>/dev/null
done
# anything of this run still alive or mounted (only paths under this run's own directory)
left=$(pgrep -af "$work/tmp/$label/"); mnt=$(awk -v d="$work/tmp/$label/" 'index($2, d) == 1 {print $2}' /proc/mounts)
if [ -n "$left$mnt" ]; then echo "leftovers: $left $mnt" | tee -a "$out/run.txt"; else rm -rf "$work/tmp/$label"; fi
cat "$out/run.txt"; tail -n 3 "$out/test.txt"
