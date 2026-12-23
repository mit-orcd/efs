#!/bin/sh
# K387/K502 release-gate cell, from the root of a built tree (FUSE, 12 mounts):  sh scripts/evidence/k387/gate.sh DIR
# The tree: make all tests/faults/efsd. DIR: an empty run directory on a data volume, outside the tree. Part 1: 12 mounts, one connection each per member.
# Part 2: member 3 restarted under 12 busy mounts, on a copy of the tree built with a connection limit of 128.
# PASS: the last line, rc 0. NOTRUN: rc 77 (no FUSE).
set -u
DIR=$1; mkdir -p "$DIR/stores" || exit 1
export EFS_STORE_ROOT="$DIR/stores" TMPDIR="$DIR/stores"
fail() { echo "K387 gate: FAIL $*"; exit 1; }

python3 scripts/evidence/k387/twelve_conn_cell.py > "$DIR/twelve.log" 2>&1; rc=$?
grep -a '^write+fsync\|^open-file\|^at unmount' "$DIR/twelve.log"
[ $rc = 77 ] && { echo "K387 gate: NOTRUN (FUSE unavailable)"; exit 77; }
[ $rc = 0 ] || fail "twelve mounts rc=$rc ($DIR/twelve.log)"
grep -q 'down_marks=0 failed_mounts=0' "$DIR/twelve.log" || fail "twelve mounts: a down mark or a failed mount"
kept=$(sed -n 's/.* kept=//p' "$DIR/twelve.log")
n=$(grep -l 'node-full: node=' "$kept"/*.log | wc -l); echo "reached, twelve: $n logs name a full member"
[ "$n" -gt 0 ] || fail "twelve mounts: the limit was never reached"

cp -a . "$DIR/cap128" && cd "$DIR/cap128" || fail "copy"
sed -i 's/define EFS_SERVER_MAX_CONNS 4096/define EFS_SERVER_MAX_CONNS 128/' src/server/server_internal.h
grep -q 'EFS_SERVER_MAX_CONNS 128' src/server/server_internal.h || fail "cap edit did not apply"
{ make -s clean && make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd; } > "$DIR/build128.log" 2>&1 || fail "build ($DIR/build128.log)"
K387_MOUNTS=12 python3 scripts/evidence/k387/limit_restart_cell.py gate 1 "$DIR/rt" > "$DIR/rt.log" 2>&1; rc=$?
grep -a 'RL CELL' "$DIR/rt.log"
[ $rc = 0 ] || fail "restart rc=$rc ($DIR/rt.log)"
grep -a 'RL CELL' "$DIR/rt.log" | grep -q '"writer_failed_calls": 0[,}]' || fail "restart: a writer call failed"
n=$(find "$DIR" -name 'w*-gate-1.log' -exec grep -l 'node-full: node=' {} + | wc -l); echo "reached, restart: $n of 12 mounts met a full member"
[ "$n" -gt 0 ] || fail "restart: the limit was never reached"
echo "K387 gate: PASS"
