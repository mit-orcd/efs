#!/bin/sh
# sh run_report_copy.sh <built tree> <out dir> <ports lo-hi> <tcp|rdma> <runs>
# K205: member 3 holds the forwarded size report (REPORT_PUBLISH, cmd tag 41), is stopped until the first call has
# returned, and the held copy is released: at once after the resume, once member 3 caught up as a follower, and once it
# leads group 2 again. Build first, on a copy of the tree:
#   python3 scripts/evidence/k205/trace_forward.py . && python3 scripts/evidence/k205/trace_report_copy.py .
#   make -j8 all tests/faults/efsd
# Each run prints the report lines of members 2, 3 and 4 in time order. The append is sent from an unaligned buffer
# (two requests): one aligned request publishes with the append itself and sends no REPORT_PUBLISH.
# CASE=stopped-scatter: three pwrite()s and one fsync(), a report with more than one record.
export EFS_K205_UNALIGNED=1
tree=$1 out=$2 ports=$3 tr=$4 runs=$5
for order in ${ORDERS-at-once follower leader}; do
  n=1
  while [ "$n" -le "$runs" ]; do
    echo "ORDER $order run $n"
    late=$order
    [ "$order" = at-once ] && late=
    CASES= ROUND= HOLDS=${CASE-stopped-append}/1:41 EFS_K205_LATE=$late EFS_K205_AFTER='k205-report answer' \
      sh "$tree/scripts/evidence/k205/run_stopped_calls.sh" "$tree" "$out/$order-$n" "$ports" "$tr" 0
    for i in 2 3 4; do
      grep -hE 'k205-report [^b]|forward-any cmd=41 |EFS_FAULT_HOLD_REQUEST_FILE|became leader|leader steps down' \
        "$out/$order-$n"/*-hold1-41/n$i*.log 2>/dev/null | grep -vE 'group=0 ' | sed "s/^/n$i /" | cut -c1-260
    done
    n=$((n + 1))
  done
done
echo REPORT-COPY-DONE
