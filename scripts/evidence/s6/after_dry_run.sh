#!/bin/bash
# after_dry_run.sh ARTIFACTS SHA
# node9900 after the dry run's tcp.rc and the coordinator's go line (docs/status/2026-11/candidate-run-driver-20261124.md),
# in this order and nothing beside it: the K017 150 s smoke, ONE 3600 s K017 run, then group DC alone.
# SHA and the trees /tmp/efs-s6-{src,faults} are the dry run's. ARTIFACTS/after-driver holds `git archive HEAD scripts` of the
# current branch: its DC group and K017 harness run. Run inside screen with EFS_FUSE_PREFIX set. Stage lines go to
# ARTIFACTS/after.status; ARTIFACTS/after.rc is the done marker. A failed smoke or a leftover daemon stops the script.
set -u
A=$1 SHA=$2
export TMPDIR=/tmp/efs-s6-tmp EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:?} EFS_TRANSPORT=tcp
R=/tmp/efs-s6-run D=$A/after-driver/scripts F=/tmp/efs-s6-faults
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$A/after.status"; }
done_() { say "END $*"; echo "$*" > "$A/after.rc"; exit; }
[ -f "$A/tcp.rc" ] || { echo "no $A/tcp.rc" >&2; exit 2; }
for d in $R/hg-rerun $R/dc "$A/hg-rerun" "$A/dc-only" "$A/after.rc"; do [ -e "$d" ] && { echo "$d exists" >&2; exit 2; }; done
pgrep -x efsd > /dev/null && done_ "SETUP an efsd is running"
mkdir -p $R/hg-rerun "$A/hg-rerun"

cp "$D/evidence/k17/c1_one_host.py" "$D/evidence/k17/space_series.py" $F/scripts/evidence/k17/ || done_ "SETUP copy"
sha256sum $F/{efsd,efs-fuse,efs-mgmt} $F/scripts/evidence/k17/{c1_one_host,space_series}.py > "$A/hg-rerun/identity.txt"

hg() { # name load_seconds ceiling_seconds
  local w=$R/hg-rerun/$1 rc
  (cd $F && timeout -k 60 "$3" python3 scripts/evidence/k17/c1_one_host.py --seconds "$2" --work "$w") > "$A/hg-rerun/$1.out" 2>&1
  rc=$?
  say "hg $1 rc=$rc $(grep -m1 '^VERDICT K17' "$A/hg-rerun/$1.out" | cut -c1-200)"
  # logs and tables only, from W/out and W/k17: never the stores below them or a mount a killed run left behind
  (cd "$w" && find . -maxdepth 2 -xdev -type f \( -name '*.log' -o -name '*.tsv' -o -name '*.txt' -o -name '*.json' \) -size -50M -print0 | tar --null -T - -cf -) |
    (mkdir "$A/hg-rerun/$1" && tar -C "$A/hg-rerun/$1" -xf -)
  return $rc
}
smoke_ok() {
  local w=$R/hg-rerun/smoke
  grep -q 'Storage quota: explicit 6.00 GiB' $w/k17/n1.log || { say "smoke: no 6 GiB quota line in n1.log"; return 1; }
  [ "$(awk -F'\t' 'NR>1 && $3 ~ /^[0-9]+$/ && $6+0>0 {print $2}' $w/out/space.tsv | sort -u | wc -l)" -eq 3 ] ||
    { say "smoke: space.tsv lacks data_bytes and tree bytes for 3 members"; return 1; }
  grep -q '^VERDICT K17 PASS' "$A/hg-rerun/smoke.out" || { say "smoke: no VERDICT K17 PASS"; return 1; }
}
{ hg smoke 150 900 && smoke_ok; } || done_ "SMOKE-FAILED: no long run, DC not started"
say "smoke checks ok"
hg long 3600 4500
python3 $F/scripts/evidence/k17/space_series.py $R/hg-rerun/long/out/space.tsv > "$A/hg-rerun/series.txt" 2>&1
say "series: $(tail -1 "$A/hg-rerun/series.txt")"
(cd "$A/hg-rerun" && find . -type f ! -name SHA256SUMS -print0 | xargs -0 sha256sum > SHA256SUMS)
{ pgrep -x efsd > /dev/null || pgrep -f "[e]fs-fuse.*$R/hg-rerun" > /dev/null; } && done_ "LEFTOVER daemon after K017: DC not started"

say "dc start"
(cd /tmp/efs-s6-src && python3 "$D/candidate_run.py" --transport tcp --groups DC --skip Q3T,Q6T,Q9T --src /tmp/efs-s6-src --faults $F \
  --sha "$SHA" --dir $R/dc) > "$A/dc-only.out" 2>&1
rc=$?
# once, in sequence: the attempt's files and the decoder output without its build tree (absent when DC was refused)
(cd $R/dc && tar --exclude=decoder/build -cf - logs groups.tsv results.tsv results.md SHA256SUMS complete $([ -d decoder ] && echo decoder)) |
  (mkdir "$A/dc-only" && tar -C "$A/dc-only" -xf -) && (cd "$A/dc-only" && sha256sum --quiet -c SHA256SUMS) || done_ "DC rc=$rc COPY-FAILED"
if [ -f $R/dc/decoder/SHA256SUMS ]; then
  (cd "$A/dc-only/decoder" && sha256sum --quiet -c SHA256SUMS) || done_ "DC rc=$rc COPY-FAILED decoder"
else
  say "dc: no decoder/SHA256SUMS (the check did not run to its end)"
fi
say "dc copy $(du -sh "$A/dc-only" | cut -f1)"
done_ "DC rc=$rc"
