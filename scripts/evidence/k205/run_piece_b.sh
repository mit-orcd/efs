#!/bin/sh
# sh run_piece_b.sh <dir> <ports lo-hi>
# K205 piece B, forced on six members: write()+fsync() on an O_APPEND descriptor with member 3 holding the first
# forwarded PREPARE batch of the reservation and stopped. <dir> holds three built trees, each patched by
# trace_forward.py and trace_prepare_apply.py: before (the base commit), tree (the change), after-nc (the change,
# patched with --no-close-check). Output and member logs go under <dir>/runs/. After each held-order run it prints
# the held-copy refusals and every lane PREPARE verdict other than 0.
dir=$1 ports=$2
run() { # run <tree> <name> <rounds> <cases>
  CASES= ROUND=$4 sh "$dir/$1/scripts/evidence/k205/run_stopped_calls.sh" "$dir/$1" "$dir/runs/$2" "$ports" tcp "$3"
}
lines() {
  for f in "$dir/runs/$1"/tcp-*/n[1-6]*.log; do
    grep -hE 'forwarded PREPARE refused|k205-apply prepare .* rc=-|EFS_FAULT_HOLD_REQUEST_FILE holds' "$f" |
      sed "s/^/$(basename "$f" .log) /" | cut -c1-200
  done | sort -k2 | head -${2:-24}
}
echo "== BEFORE"
run before before 3 stopped-append
run before before-two 2 "stopped-append:second stopped-append:held"
echo "== AFTER"
run tree after 3 stopped-append
run tree after-two 2 "stopped-append:second stopped-append:held"
for order in at-once follower leader; do
  late=$order
  [ "$order" = at-once ] && late=
  for n in 1 2 3; do
    echo "== HELD close-check order=$order run=$n"
    EFS_K205_LATE=$late EFS_K205_AFTER='forwarded PREPARE refused|k205-apply prepare .* rc=-' \
      run tree "held-$order-$n" 1 stopped-append
    lines "held-$order-$n"
    echo "== HELD no-close-check order=$order run=$n"
    if [ "$order" = leader ]; then
      EFS_K205_LATE=$late EFS_K205_AFTER='k205-apply prepare .* rc=-' run after-nc "nc-$order-$n" 1 stopped-append
    else
      EFS_K205_LATE=$late run after-nc "nc-$order-$n" 1 stopped-append
    fi
    lines "nc-$order-$n"
  done
done
echo "== AFTER ABORT"
run tree abort 3 after-abort-append
echo PIECE-B-DONE
