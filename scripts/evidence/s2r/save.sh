#!/bin/bash
# SHA=<sha9> save.sh GROUP...: copy finished attempts from /tmp/efs-stage2-run to joined-<sha9> on the shared home.
# Logs and result files only: no runtime stores (data/, meta/, mdraft/), no payloads. Verified before it says saved.
set -u
B=$HOME/efs-artifacts/stage2-followup-20261130
A=$B/$(hostname -s) J=$B/joined-${SHA:?}
F=(--prune-empty-dirs --exclude=mdraft/ --exclude=data/ --exclude=meta/ --include='*/' --include='*.log' --include='*.tsv'
   --include='*.json' --include='*.jsonl' --include='*.md' --include='*.txt' --include=complete --include=SHA256SUMS --exclude='*')
for G in "$@"; do
  R=/tmp/efs-stage2-run/$G
  [ -f $R/complete ] || { echo "$G: no finished run in $R"; continue; }
  [ ! -e $J/$G/results.tsv ] || cmp -s $R/results.tsv $J/$G/results.tsv || { echo "$G SAVE FAILED: another attempt is saved in $J/$G" | tee -a $A/runs.log; continue; }
  if rsync -a "${F[@]}" $R/ $J/$G/ && awk '{print $2}' $R/SHA256SUMS | rsync -a --files-from=- $R/ $J/$G/ &&
     (cd $J/$G && sha256sum -c --quiet SHA256SUMS) &&
     left=$(rsync -ac -n --itemize-changes "${F[@]}" $R/ $J/$G/) && ! grep -q '^>f' <<<"$left"; then
    n=$(($(find $R -type f | wc -l) - $(find $J/$G -type f ! -name PRUNED.txt | wc -l)))
    [ $n -eq 0 ] || echo "$n files not copied from $R: runtime stores (data/, meta/, mdraft/), payloads and other files that are not log, tsv, json, jsonl, md or txt; the commit and the group command recreate them" > $J/$G/PRUNED.txt
    echo "$G saved $(date '+%F %T') $(du -sh $J/$G | cut -f1), $n files left out" | tee -a $A/runs.log
  else echo "$G SAVE FAILED" | tee -a $A/runs.log; fi
done
