#!/bin/bash
# K208 step 1 gate. usage: gate.sh RUNDIR [cell...]  (RUNDIR/base and RUNDIR/proto are built trees, both with this rounds.py)
R=$1; shift
export EFS_STORE_ROOT=$R/stores K208_STORM_S=${K208_STORM_S:-35} K208_STORM_ROUNDS=${K208_STORM_ROUNDS:-2}
declare -A CELL=(
  [base-even]="base K208_CHUNK=20 K208_PREWRITE=1"            [base-odd]="base K208_CHUNK=21 K208_PREWRITE=1"
  [proto-even]="proto K208_CHUNK=20 K208_PREWRITE=1"          [proto-odd]="proto K208_CHUNK=21 K208_PREWRITE=1"
  [fresh-even]="proto K208_CHUNK=20"                          [fresh-odd]="proto K208_CHUNK=21"
  [cut-even]="proto K208_CHUNK=20 K208_PREWRITE=1 K208_CUT_INTO=1"
  [cut-odd]="proto K208_CHUNK=21 K208_PREWRITE=1 K208_CUT_INTO=1"
  [proto-1mib]="proto" )
[ $# -gt 0 ] || set -- base-even base-odd proto-even proto-odd fresh-even fresh-odd cut-even cut-odd proto-1mib
echo "start $(date -u +%FT%TZ) $(hostname) nproc=$(nproc) load $(cut -d' ' -f1-3 /proc/loadavg)"
for name; do
  read -r tree env <<< "${CELL[$name]}"
  mkdir -p $R/tmp/$name
  (cd $R/$tree && env TMPDIR=$R/tmp/$name $env timeout 900 python3 scripts/evidence/k208/rounds.py 0 storm) > $R/gate-$name.log 2>&1
  echo "$name rc=$? load $(cut -d' ' -f1 /proc/loadavg)"
done
echo "DONE $(date -u +%FT%TZ)"
