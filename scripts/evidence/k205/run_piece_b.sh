#!/bin/sh
# sh run_piece_b.sh <dir> <ports lo-hi>
# K205 piece B, forced on six members: write()+fsync() on an O_APPEND descriptor with member 3 holding the first
# forwarded PREPARE batch of the reservation and stopped. <dir> holds three built trees, each patched by
# trace_forward.py and trace_prepare_apply.py: before (the base commit), tree (the change), after-nc (the change,
# patched with --no-close-check). Output and member logs go under <dir>/runs/. Prints how long member 2 waited on each
# forwarded batch to member 3, and what became of every held copy (held_copy.py).
dir=$1 ports=$2
run() { # run <tree> <name> <rounds> <cases>
  CASES= ROUND=$4 sh "$dir/$1/scripts/evidence/k205/run_stopped_calls.sh" "$dir/$1" "$dir/runs/$2" "$ports" tcp "$3"
}
waits() { # forwarded PREPARE batches (command 88, inner 5) member 2 reported slow
  for f in "$dir/runs/$1"/tcp-*/n2.log; do
    grep -h 'forward-slow cmd=88 sub=5 group=2' "$f" | sed "s/ kinds=.*//; s/^/$(basename "$(dirname "$f")") /" |
      cut -c1-220 | head -3
  done
}
held() { for d in "$dir/runs/$1"/tcp-*; do python3 "$dir/tree/scripts/evidence/k205/held_copy.py" "$d" 2>&1; done; }
for t in before tree; do
  n=after
  [ $t = before ] && n=before
  echo "== $n"
  run $t $n 3 stopped-append
  waits $n
  run $t $n-two 2 "stopped-append:second stopped-append:held"
  waits $n-two
done
for order in at-once follower leader; do
  late=$order
  [ "$order" = at-once ] && late=
  for n in 1 2 3; do
    for t in tree:held after-nc:nc; do
      echo "== HELD ${t#*:} order=$order run=$n"
      EFS_K205_LATE=$late EFS_K205_AFTER='forwarded PREPARE refused|k205-late answer' \
        run "${t%:*}" "${t#*:}-$order-$n" 1 stopped-append
      held "${t#*:}-$order-$n"
    done
  done
done
echo "== AFTER ABORT"
run tree abort 3 after-abort-append
held abort
echo PIECE-B-DONE
