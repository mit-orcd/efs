#!/bin/bash
# run_one.sh NAME CMD...   (pre-candidate sweep, 2026-11-19)
# Run CMD from the current built tree and record raw output plus start, end, uptime, rc and seconds under
# $ART (default ~/efs-artifacts/precandidate-20261119): NAME.log, NAME.rc, NAME.meta. Raw files stay outside Git.
# Needs EFS_FUSE_PREFIX and TMPDIR exported by the caller. Run long ones inside `screen`.
set -u
ART=${ART:-$HOME/efs-artifacts/precandidate-20261119}; N=${1:?name}; shift
mkdir -p "$ART"; rm -f "$ART/$N.rc"
s=$(date +%s)
{ echo "host=$(hostname) start=$(date -u +%FT%TZ) cmd=$*"; echo "uptime_start=$(uptime)"; } > "$ART/$N.meta"
"$@" > "$ART/$N.log" 2>&1; rc=$?
{ echo "end=$(date -u +%FT%TZ) secs=$(( $(date +%s)-s )) rc=$rc"; echo "uptime_end=$(uptime)"; } >> "$ART/$N.meta"
echo $rc > "$ART/$N.rc"
