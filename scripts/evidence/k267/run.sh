#!/bin/bash
# K267: build stock, probed and prototype copies, run blake3-bench and drive.py on each. usage: run.sh BASE   (BASE/src = clean tree; results in BASE/out)
set -eu
B=$1; E=$B/src/scripts/evidence/k267
mkdir -p "$B/out"
cp -a "$B/src" "$B/probe"
python3 "$E/probe.py" "$B/probe"
cp -a "$B/probe" "$B/proto"
python3 "$E/proto.py" "$B/proto"
for t in src probe proto; do make -C "$B/$t" -j16 all efsd >"$B/out/make-$t.log" 2>&1; done
make -C "$B/src" blake3-bench >>"$B/out/make-src.log" 2>&1
cp -a "$B/src" "$B/avx2"
echo 'CFLAGS += -DBLAKE3_NO_AVX512' >>"$B/avx2/Makefile"
make -C "$B/avx2" clean >/dev/null
make -C "$B/avx2" -j16 blake3-bench >"$B/out/make-avx2.log" 2>&1
for t in src avx2; do for s in 64K 256K 1M; do echo "-- $t $s"; "$B/$t/blake3-bench" --threads 1 --size $s --time 3; done; done >"$B/out/blake3.txt"
for t in src probe proto; do
    uptime >"$B/out/$t.txt"
    python3 "$E/drive.py" "$B/$t" "$B/w-$t" >>"$B/out/$t.txt" 2>&1 || echo FAILED >>"$B/out/$t.txt"
    "$HOME/bin/edelete" --force --delete "$B/w-$t" >/dev/null
done
echo done >"$B/out/done"
