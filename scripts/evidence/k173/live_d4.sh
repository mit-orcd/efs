#!/bin/bash
# K173 live proof on one host: the d4-progress qualify gate RUNS times at 3 members, then the two loopback tests
# that drain through the same driver (test_d4_progress, test_d4_plateau) and the first again with pack compaction
# running from the start. usage: live_d4.sh BUILT_TREE SHA ARTIFACT_DIR [RUNS]
# BUILT_TREE has `make all efsd efs-fuse efs-mgmt tests/faults/efsd` done; EFS_FUSE_PREFIX set as for that build;
# RDMA_DEV set runs the gate over RDMA. Run inside screen on a quiet host. Stores go to a run directory under TMPDIR that is
# removed; the gate's result files and logs are kept in ARTIFACT_DIR (outside Git). About 15 minutes per gate run.
set -u
tree=$1 sha=$2 n=${4:-3}
mkdir -p "$3" && A=$(cd "$3" && pwd) && cd "$tree" || exit 2
for i in $(seq 1 "$n"); do
  R=$(mktemp -d "${TMPDIR:-/tmp}/efs-r2-k173-run.XXXXXX") || exit 2
  { date -u +%FT%TZ; cat /proc/loadavg; echo "efsd processes: $(pgrep -c -x efsd)"; SCREENDIR=$HOME/.screen screen -ls; } > "$A/run$i-start.txt" 2>&1
  python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate "$sha" \
    --work "$R/w" --out "$R/o" --gates d4-progress ${RDMA_DEV:+--rdma-dev "$RDMA_DEV"} > "$A/run$i.log" 2>&1
  echo "rc=$?" >> "$A/run$i.log"
  [ -d "$R/o" ] && tar -C "$R" -czf "$A/run$i-out.tar.gz" o
  python3 -I - "$R/o" >> "$A/verdicts.txt" 2>&1 <<'EOF'
import datetime, json, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
for p in root.rglob('d4-result.json'):
    d = json.loads(p.read_text())
    print(d['verdict'], d['reason'][:700], 'drain_s', d['measured'].get('drain_s'), d['measured'].get('drain_state'))
# For the review: which leaders the holed/underfilled counts came from (both groups?) and whether each
# leader's 30 s segment summary kept coming.
for p in root.rglob('d4-samples.json'):
    seen = {', '.join(x['pack']['leaders']) for x in json.loads(p.read_text()) if x['phase'] == 'drain' and x['pack']}
    print('drain sample leaders (node:groups)', sorted(seen))
for p in sorted(root.rglob('efsd-n*.log')):
    at = {}
    for line in p.open(errors='replace'):
        m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)[.\d]*Z packer: segments group=(\d+) ', line)
        if m:
            at.setdefault(m[2], []).append(datetime.datetime.fromisoformat(m[1]))
    for g, t in sorted(at.items()):
        gap = max(((b - a).total_seconds() for a, b in zip(t, t[1:])), default=None)
        print(p.name, 'group', g, 'segment summaries', len(t), 'from', t[0].time(), 'to', t[-1].time(), 'largest gap s', gap)
EOF
  # never delete under a mount or a live process of this run
  if grep -q " $R" /proc/mounts || pgrep -f "$R" > /dev/null; then echo "run $i: $R still in use, kept" >> "$A/verdicts.txt"
  else ~/bin/edelete --force --delete "$R" > /dev/null 2>&1; fi
done
loopback() { # NAME TEST [EFS_D4_WINDOW]
  EFS_D4_WINDOW=${3:-} EFS_D4_ARTIFACTS="$A/$1" timeout 600 python3 "tests/$2.py" > "$A/$1.log" 2>&1
  echo "rc=$?" >> "$A/$1.log"
  { echo "$1:"; tail -3 "$A/$1.log"; } >> "$A/verdicts.txt"
}
loopback progress test_d4_progress
loopback plateau test_d4_plateau
loopback window-in test_d4_progress in
echo done > "$A/DONE"
