#!/bin/sh
# usage: run.sh TREE WORK   (TREE: probe.py applied, then `make -j all efsd`; WORK: on a quiet local block device)
# The whole A11-G matrix, about 80 minutes: 1 GiB file (the specified fixture) and 64 MiB (enough writes per chunk in
# 60 s for the span chains to reach their steady state). One JSON line per trial in WORK/results.jsonl.
set -e
tree=$1; work=$2
export EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-24100-24199}
for spec in "rand4k 1024" "rand16k 1024" "unal16k 1024" "dbmix 1024" "seq1m 1024" \
            "rand4k 64" "rand16k 64" "unal16k 64" "dbmix 64"; do
    python3 "$tree/scripts/evidence/a11g/drive.py" "$tree" "$work" $spec 60 3 >> "$work/results.jsonl"
done
