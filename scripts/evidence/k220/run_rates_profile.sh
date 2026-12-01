#!/bin/sh
# sh run_rates_profile.sh <tree 19229fbd3> <tree head> <tree head+no_row_read.patch> <out dir>
# K220, three built trees (make all efsd), one quiet host, unprivileged user namespaces for uid 0, perf with
# kernel.perf_event_paranoid <= 1. EFS_EVIDENCE_PORTS=lo-hi is required; EFS_RUN_RM as in run_write.sh.
#   smoke    one round under perf record, uid 0 included: stop here if perf cannot attach or sees no write handler
#   rate     19229fbd3 against head, 4 KiB x 1 and x 8 and 1 MiB x 1, 10 rounds, no perf
#   control  head against the control (non-root writes without reading the held row), 4 KiB x 8, 10 rounds, no perf
#   stat     19229fbd3 against head, 4 KiB x 8 under perf stat, 10 rounds
#   record   19229fbd3 against head, 4 KiB x 8 under perf record, 6 rounds
here=$(cd "$(dirname "$0")" && pwd)
w=$here/../write-getattr/run_write.sh
old=$1 head=$2 norow=$3 out=$4
step() { echo "$(date +%T) $1 start load $(cut -d' ' -f1-3 /proc/loadavg)"; }

step smoke
EFS_WR_CELLS=4k:8 EFS_WR_PERF=record sh "$w" "$head" "$head" "$out/smoke/rate" rate 1
python3 "$here/perf_write.py" "$out/smoke/rate" > "$out/smoke.md" || { echo "SMOKE FAILED"; exit 1; }
python3 - "$out/smoke.md" <<'EOF' || { echo "SMOKE FAILED: no write handler samples"; exit 1; }
import sys
rows = [x for x in open(sys.argv[1]) if x.startswith('| under a write handler |')]
cells = [r.split('|')[2:-1] for r in rows]  # two tables, four runs each (both writers, both trees)
assert len(cells) == 2 and all(len(c) == 4 and all(int(v) > 0 for v in c) for c in cells), rows
EOF

step rate
EFS_WR_CELLS=4k:1,4k:8,1m:1 sh "$w" "$old" "$head" "$out/series/rate" rate 10
step control
EFS_WR_CELLS=4k:8 sh "$w" "$head" "$norow" "$out/control/rate" rate 10
step stat
EFS_WR_CELLS=4k:8 EFS_WR_PERF=stat sh "$w" "$old" "$head" "$out/stat/rate" rate 10
step record
EFS_WR_CELLS=4k:8 EFS_WR_PERF=record sh "$w" "$old" "$head" "$out/record/rate" rate 6

step summaries
for s in series control; do
  python3 "$here/../write-getattr/summarize.py" "$out/$s" > "$out/$s.md" 2>&1
  echo "summarize $s rc=$?"
done
python3 "$here/perf_write.py" "$out/stat/rate" "$out/record/rate" > "$out/perf.md" 2>&1
echo "perf summary rc=$?"
step done
echo MEAS-DONE
