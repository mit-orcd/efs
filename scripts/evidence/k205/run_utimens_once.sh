#!/bin/bash
# bash run_utimens_once.sh <before tree> <after tree> <out dir> <ports lo, a multiple of 100> <step>...
# K205 utimens() PREPARE resend, the runs of docs/status/2026-11/k205-utimens-once-20261130.md. Both trees are built
# with `make all tests/faults/efsd`. One cluster at a time except `load`. Ports lo to lo+99. Linux, FUSE, no bc needed
# beyond the gate times. RDMA: export EFS_TRANSPORT=rdma EFS_RDMA_DEV=<device>. Steps, in the order given:
#   forced  stopped pairs before/after (ROUNDS_PAIR, 6), held (3), second (3), after-ABORT (ROUNDS_ABORT, 6),
#           the earlier K205 cases and three gate tests on the after tree
#   load    held (3) and plain (3) stopped runs on the after tree beside scripts/evidence/k209/stress.py (ports lo+50..99)
#   rates   rates.py alternating before/after: RATE_ROUNDS (3) rounds of RATE_SECONDS (15) s of RATE_CELLS (all)
#   san     tsan then asan entries of the files this change touches (builds under <out>/san-*)
# One result line per run on stdout; logs in <out dir>; utimens_summary.py <out>/*.log prints the forced figures.
B=$(cd "$1" && pwd) && A=$(cd "$2" && pwd) && mkdir -p "$3/tmp" && R=$(cd "$3" && pwd) && P=$4 || exit 1
shift 4
export TMPDIR=$R/tmp
ALL=$P-$((P + 99)); LOW=$P-$((P + 49)); HIGH=$((P + 50))-$((P + 99))
export EFS_K205_PORTS=$ALL EFS_EVIDENCE_PORTS=$ALL
F=$A/scripts/evidence/k205/forced_prepare.py
one() { local label=$1; shift; timeout 300 python3 "$F" "$@" > "$R/$label.log" 2>&1; echo "$label rc=$?"; }
left() { echo "listeners=$(ss -ltnH | awk '{print $4}' | grep -cE ":($(seq -s '|' "$P" $((P + 99))))\$") mounts=$(grep -c "$R" /proc/mounts)"; }

forced() {
  for r in $(seq "${ROUNDS_PAIR:-6}"); do one pair-before-$r "$B" stopped-utimens; one pair-after-$r "$A" stopped-utimens; done
  for r in 1 2 3; do one held-before-$r "$B" stopped-utimens held; one held-after-$r "$A" stopped-utimens held; done
  for r in 1 2 3; do one second-after-$r "$A" stopped-utimens second; done
  for r in $(seq "${ROUNDS_ABORT:-6}"); do one abort-utimens-after-$r "$A" after-abort-utimens; done
  for c in after-abort-write after-abort-truncate after-commit-write stopped-write stopped-truncate; do one old-$c "$A" $c; done
  for t in test_k205_utimens_stopped test_k205_prepare_stopped test_k205_forward_cut; do
    s=$(date +%s%N); (cd "$A" && timeout 120 python3 tests/$t.py) > "$R/$t.log" 2>&1
    echo "$t rc=$? $(( ($(date +%s%N) - s) / 1000000 )) ms"
  done
}

load() {
  (cd "$A" && K208_GAP_S=0.3 EFS_EVIDENCE_PORTS=$HIGH timeout -k 30 420 python3 -u scripts/evidence/k185/gate_ports.py \
     "$A/scripts/evidence/k209/stress.py" 150 16 > "$R/stress.log" 2>&1) &
  stress=$!
  for i in $(seq 60); do
    [ "$(ss -ltnH | awk '{print $4}' | grep -cE ":($(seq -s '|' $((P + 50)) $((P + 99))))\$")" -ge 3 ] && break
    sleep 1
  done
  sleep 20
  for c in "held-1 held" "held-2 held" "held-3 held" "plain-1" "plain-2" "plain-3"; do
    set -- $c
    echo "load-$1 start load=$(cut -d' ' -f1 /proc/loadavg) stress_alive=$(kill -0 $stress 2>/dev/null && echo 1 || echo 0)"
    EFS_K205_PORTS=$LOW one load-$1 "$A" stopped-utimens $2
    echo "load-$1 stress_alive=$(kill -0 $stress 2>/dev/null && echo 1 || echo 0)"
  done
  wait $stress; echo "stress rc=$?"
}

rates() {
  for r in $(seq "${RATE_ROUNDS:-3}"); do
    for t in before after; do
      tree=$B; [ $t = after ] && tree=$A
      timeout $((${RATE_SECONDS:-15} * 6 + 300)) python3 "$A/scripts/evidence/k205/rates.py" "$tree" "${RATE_SECONDS:-15}" \
        ${RATE_CELLS:-} > "$R/rates-$t-$r.log" 2>&1
      echo "rates $t $r rc=$? $(grep '^K205 rates' "$R/rates-$t-$r.log" | cut -c12-)"
    done
  done
}

san() {
  printf '%s|tests/%s\n' txn test_txn txn_retire test_txn_retire pub_stage test_pub_stage k211_pin_claim test_k211_pin_claim \
    sim test_sim txn_batch_apply test_txn_batch_apply.py txn_batch_mixed test_txn_batch_mixed.py \
    mtime_prepare_batch test_mtime_prepare_batch.py append_owner_guard test_append_owner_guard.py \
    u4_utimens_receipt test_u4_utimens_receipt.py k205_utimens_stopped_live test_k205_utimens_stopped.py \
    k205_prepare_stopped_live test_k205_prepare_stopped.py > "$R/san.list"
  for mode in tsan asan; do
    L=$R/san-$mode; mkdir -p "$L" "$R/shim-$mode"
    case $mode in tsan) f="-fsanitize=thread" ;; *) f="-fsanitize=address,undefined -fno-omit-frame-pointer" ;; esac
    printf '#!/bin/sh\nexec /usr/bin/gcc %s "$@"\n' "$f" > "$R/shim-$mode/cc"; chmod 755 "$R/shim-$mode/cc"
    (cd "$A" && EFS_SAN_LOGDIR=$L EFS_SAN_ONLY="meta_apply txn k205_forward_cut_live" \
       timeout 1500 bash tests/sanitizer_check.sh $mode) > "$R/san-$mode.log" 2>&1
    echo "san $mode default rc=$? $(grep '^VERDICT' "$R/san-$mode.log")"
    (cd "$L/build" && PATH=$R/shim-$mode:$PATH EFS_SAN_LIST=$R/san.list EFS_SAN_LOGDIR=$L-own \
       timeout 1500 bash tests/sanitizer_check.sh $mode) > "$R/san-$mode-own.log" 2>&1  # relative: runs in the built copy
    echo "san $mode own rc=$? $(grep '^VERDICT' "$R/san-$mode-own.log")"
  done
}

for step in "$@"; do $step; left; done
echo ALL-DONE
