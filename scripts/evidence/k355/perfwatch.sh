#!/bin/bash
# Waits for the seed member's reclaim to start, then records 15 s of perf on the efsd process.
TAG=$1
for i in $(seq 1 2400); do
  j=$(~/k355/efs-mgmt gc-status 10.1.223.61:9301 2>/dev/null | grep -o 'journal_records=[0-9]*' | cut -d= -f2)
  if [ -n "$j" ] && [ "$j" -gt 0 ]; then
    pid=$(pgrep -x efsd | head -1)
    perf record -F 499 -g -p "$pid" -o ~/k355/out/perf-$TAG.data -- sleep 15 >~/k355/out/perf-$TAG.rec.log 2>&1
    perf report -i ~/k355/out/perf-$TAG.data --stdio --no-children 2>/dev/null | grep '%' | head -60 > ~/k355/out/perf-$TAG.report.txt
    echo done >> ~/k355/out/perf-$TAG.report.txt
    exit 0
  fi
  sleep 0.5
done
echo timeout > ~/k355/out/perf-$TAG.report.txt
