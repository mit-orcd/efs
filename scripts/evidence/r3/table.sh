#!/bin/bash
# The R3 table for one built tree: the K167 script, the full matrix (two runs) and the write cases, each through run.sh.
# usage: table.sh PREFIX TREE  (TREE is a directory under ~/efs-r3, built; run.sh, ports.py and stale_attrs.py are there)
P=$1 T=$HOME/efs-r3/$2; A=$HOME/efs-artifacts/r3-20261127; cd $HOME/efs-r3 || exit 2
cases() { local out= s o; for s in $1; do for o in trunc_down trunc_up rewrite_short utime_back utime_fwd chmod; do out=$out,$s:$o; done; done; echo ${out#,}; }
r() { bash $HOME/efs-r3/run.sh "$@" || echo "run $1 refused"; grep -q '^rc=0' $A/$1.out || echo "run $1 not rc=0"; }
r $P-live $T $T/scripts/evidence/k167/stale_view_live.py KEEP=$A/$P-live-logs
r $P-m1 $T $HOME/efs-r3/stale_attrs.py KEEP=$A/$P-m1-logs CASES=$(cases "closed fsync_closed open_written open_synced open_readonly never_opened mknod selftrunc selfutime selfchmod")
r $P-m2 $T $HOME/efs-r3/stale_attrs.py KEEP=$A/$P-m2-logs CASES=$(cases "renamed_new renamed_over renamed_dir renamed_only renamed_held open_written_renamed")
r $P-write $T $HOME/efs-r3/stale_attrs.py KEEP=$A/$P-write-logs CASES=closed:trunc_down:write_new,never_opened:trunc_down:write_new,renamed_new:trunc_down:write_new,renamed_over:trunc_down:write_new,renamed_only:trunc_down:write_new,renamed_held_rw:trunc_down:write_held,renamed_held_ap:trunc_down:append_held,renamed_only:rewrite_short:write_new,renamed_only:utime_back:fsync_new
grep -l 'budget reached' $A/$P-*.out; grep -c . $A/$P-*.out; echo "left: efsd $(pgrep -c -x efsd) mounts $(grep -c efs-r3 /proc/mounts)"
