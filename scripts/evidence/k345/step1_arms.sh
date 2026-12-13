#!/bin/bash
# K345 step one: interleaved arms beside one load (load.py), split leaders, TCP. K345_WRITERS (40) fdatasync()
# writers and K345_CPUS (0) busy processes set the load.
# Usage: step1_arms.sh RUNS OUT ARM=TREE...; trees built `make EFS_FAULTS=1 efsd efs-mgmt efs-fuse tests/faults/efsd`
# after step1_stamps.py. Needs EFS_STORE_ROOT and TMPDIR. Each round runs the arms in turn, the order alternating.
set -u
runs=$1 out=$2; shift 2
arms=("$@")
mkdir -p "$out" "$EFS_STORE_ROOT/load"
python3 "${arms[0]#*=}/scripts/evidence/k329/load.py" "$EFS_STORE_ROOT/load" "${K345_CPUS:-0}" "${K345_WRITERS:-40}" &
load=$!
trap 'kill $load; wait $load' EXIT
sleep 30   # the load average and pressure figures are of the load, not of its start
for i in $(seq "$runs"); do
    order=("${arms[@]}")
    if (( i % 2 == 0 )); then order=(); for a in "${arms[@]}"; do order=("$a" "${order[@]}"); done; fi
    for a in "${order[@]}"; do
        name=${a%%=*} tree=${a#*=}
        { echo "BEFORE $(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) io: $(tail -1 /proc/pressure/io)"
          (cd "$tree" && K345_KEEP="$out/$name-$i" EFS_TRANSPORT=tcp EFS_DCACHE_TRACE=1 timeout -k 10 180 \
              python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k236/stat_beside_times.py split)
          echo "EXIT $?"
        } > "$out/$name-$i.out" 2>&1
        echo "$name $i: $(grep -E '^(STAT|EXIT|LEADERS)' "$out/$name-$i.out" | tr '\n' ' ')"
    done
done
echo DONE
