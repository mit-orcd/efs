#!/bin/bash
# K205 piece B (docs/status/2026-12/k205-append-once-20261201.md): the live append and K205 tests of test-long, and
# both sanitizers over every unit and harness the change edits. Usage: run_piece_b_checks.sh <tree> <out>, both
# absolute; <tree> holds `git archive <commit>`. Ports 18700 to 18799. Linux, FUSE, Python 3.9 or newer. Remove
# <tree> and <out> afterwards.
A=$1; O=$2; mkdir -p "$O/tmp"; cd "$A" || exit 1
export TMPDIR=$O/tmp EFS_K205_PORTS=18700-18799 EFS_EVIDENCE_PORTS=18700-18799 EFS_EVIDENCE_REUSE=1
make -j8 test-bins > "$O/build.log" 2>&1; echo "build rc=$?"
sha256sum tests/faults/efsd efs-fuse
live() { n=$1; shift; timeout 400 python3 scripts/evidence/k185/gate_ports.py "$@" > "$O/$n.log" 2>&1; echo "$n rc=$?"; }
for t in k205_prepare_stopped k205_utimens_stopped k205_forward_cut k41_packer_placement k129_idle_appender \
    k129_dead_appender k137_shared_append k185_read_truncate k195_read_unflushed_truncate k212_append_read \
    k188_flush_after_truncate k128_utimens_writer renamed_truncate_live pack_dup_candidate k136_utimens_lanes \
    k191_failed_append k211_append_beside; do live $t tests/test_$t.py; done
for c in truncate append utimens; do live k114_$c tests/test_k114_false_cut.py $c; done
for c in slow fenced session overwrite; do live k121_$c tests/test_k121_late_truncate.py $c; done
live k188_rewrite tests/test_k188_held_append.py rewrite
live k188_cut tests/test_k188_held_append.py cut
live k188_cases tests/test_k188_held_append.py open closed stale-cut lost relen held
{ for t in txn txn_retire meta_apply append_transaction append_cleanup query_catalog; do echo "$t|tests/test_$t"; done
  for t in append_cohort append_prepare_batch append_owner_guard append_extent mtime_prepare_batch \
    prepare_wait_progress; do echo "$t|tests/test_$t.py"; done
  for t in k205_forward_cut k205_prepare_stopped k205_utimens_stopped; do echo "${t}_live|tests/test_$t.py"; done
} > "$O/san.list"
for mode in tsan asan; do
  L=$O/san-$mode; mkdir -p "$L" "$O/shim-$mode"
  # the harnesses compile their own programs: the wrapper gives them the flags (-Wno-tsan: apply_ring.h's fence)
  case $mode in  # build flags as tests/sanitizer_check.sh has them, so make in its tree rebuilds nothing else
    tsan) s=-fsanitize=thread; f=$s; w=-Wno-tsan ;;
    *) s=-fsanitize=address,undefined; f="$s -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic"; w= ;;
  esac
  printf '#!/bin/sh\nexec /usr/bin/gcc %s "$@"\n' "$f $w" > "$O/shim-$mode/cc"; chmod 755 "$O/shim-$mode/cc"
  EFS_SAN_LOGDIR=$L EFS_SAN_ONLY="meta_apply" timeout 1500 bash tests/sanitizer_check.sh $mode > "$O/san-$mode.log" 2>&1
  echo "san $mode build rc=$? $(grep '^VERDICT' "$O/san-$mode.log")"
  (cd "$L/build" && make -s -j8 EXTRA_DEFS="$f" LDFLAGS="-lpthread -lm -ldl -libverbs $s" \
      tests/test_txn tests/test_txn_retire tests/test_append_transaction tests/test_append_cleanup tests/test_query_catalog > "$O/san-$mode-bins.log" 2>&1
    echo "san $mode bins rc=$?"
    PATH=$O/shim-$mode:$PATH EFS_SAN_LIST=$O/san.list EFS_SAN_LOGDIR=$L-own timeout 1500 bash tests/sanitizer_check.sh $mode) \
    > "$O/san-$mode-own.log" 2>&1
  echo "san $mode own rc=$?"; grep -E '^(PASS|FAIL|VERDICT|san )' "$O/san-$mode-own.log"
done
echo "listeners=$(ss -ltnH | awk '{print $4}' | grep -cE ':187[0-9][0-9]$') mounts=$(grep -c "$O" /proc/mounts)"
echo ALL-DONE
