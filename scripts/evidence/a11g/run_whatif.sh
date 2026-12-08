#!/bin/sh
# usage: run_whatif.sh TREE WORK   (TREE: probe.py then whatif_live_spans.py applied, then built)
# The 64 MiB shapes once each. One JSON line per trial in WORK/results.jsonl.
set -e
export EFS_EVIDENCE_PORTS=${EFS_EVIDENCE_PORTS:-24100-24199}
for shape in rand4k rand16k unal16k dbmix; do
    python3 "$1/scripts/evidence/a11g/drive.py" "$1" "$2" $shape 64 60 1 >> "$2/results.jsonl"
done
