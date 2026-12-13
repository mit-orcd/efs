#!/usr/bin/env bash
# Candidate dry run on one VM: each named group in its own candidate_run.py attempt, cut at 240 s.
#   COMMIT=<40 digits> bash vm_dry_run.sh GROUP...
# Needs /data1/efs/src/<12 digits> and <12 digits>-faults, built as docs/status/2026-12/c4-dryrun-vms-20261213.md says.
# Summary: /data1/efs/runs/c4dry/summary. Remove /data1/efs/{runs,mounts}/c4dry afterwards.
: "${COMMIT:?}"
S=/data1/efs/src/${COMMIT:0:12}; R=/data1/efs/runs/c4dry
mkdir -p $R/stores $R/tmp $R/a
export EFS_STORE_ROOT=$R/stores TMPDIR=$R/tmp
cd $S || exit 2
# a dry-run cutoff: a copy of the groups file with every ceiling lowered to 240 s; no budget is raised
awk -F'\t' 'BEGIN{OFS="\t"} !/^#/ && NF>5 && $1!="group" && $5>240 {$5=240} {print}' scripts/candidate_groups.tsv > $R/groups240.tsv
for g in "$@"; do
    skip=$(awk -F'\t' -v g="$g" '!/^#/ && NF>5 && $1!="group" && $1!=g {printf "%s%s", s, $1; s=","}' scripts/candidate_groups.tsv)
    t0=$(date +%s)
    python3 scripts/candidate_run.py --sha $COMMIT --src $S --faults $S-faults --dir $R/a/$g --transport tcp \
        --groups-file $R/groups240.tsv --skip $skip > $R/$g.run 2>&1
    rc=$?
    line=$(awk -F'\t' -v g="$g" '$1==g {print $2" rc="$3" wall="$4" "$6" "$7}' $R/a/$g/groups.tsv 2>/dev/null)
    left=$(ps -u "$(id -un)" -o args | grep -E "efsd|efs-fuse|efs-mgmt" | grep -v grep | wc -l)
    mnt=$(grep -c /data1/efs/mounts/c4dry /proc/mounts)
    echo "$g|driver_rc=$rc|$(($(date +%s) - t0))s|$line|leftprocs=$left|mounts=$mnt" >> $R/summary
done
echo "DONE $*" >> $R/summary
