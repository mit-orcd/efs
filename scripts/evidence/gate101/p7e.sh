#!/bin/bash
# Part 7e of the 1.0.1 gate: K508 on the VM efs4, started from the Mac (efs4 is not an ORCD host). The command and the
# floor are the k508 line of part7-rows.tsv; members and mounts run on that VM only; no privileged command.
# Exit 0 means STARTED; the result is result.txt in the run directory on efs4, which is printed.
. "$(dirname "$0")/common.sh"
commit=${1:?usage: p7e.sh COMMIT}
full=$(git -C "$GATE_ROOT" rev-parse --verify "$commit^{commit}" 2>/dev/null) || gate_fail "no commit $commit"
c=${full:0:12}
tag=" TRIAL, rows not checked"
if [ -n "${GATE_RELEASE:-}" ]; then
    [ -z "$GATE_OVERRIDDEN" ] || gate_fail "set by the caller:$GATE_OVERRIDDEN: a release run books by the coordinator's scripts only"
    [ "$(git -C "$GATE_ROOT" rev-parse "$GATE_RELEASE^{commit}")" = "$full" ] || gate_fail "COMMIT is not GATE_RELEASE; not started"
    python3 "$GATE_DIR/check_rows.py" --release "$GATE_RELEASE" --repo "$GATE_ROOT" || gate_fail "part 7 rows are not ready; not started"
    tag=""
fi
: "${CLAUDE_CODE_HOST_SESSION_ID:?set it to this session own id}"
run=gp7e-${c:0:6}-$(date +%H%M%S)
bash "$GATE_CHECKOUT" "$CLAUDE_CODE_HOST_SESSION_ID" "gate101 p7e" "1.0.1 gate part 7e: K508 cell, plain build" efs4 cluster > /dev/null \
    || gate_fail "checkout refused for efs4 (see the tracker); nothing was started"
src=/data1/efs/src/$c-k508plain d=/data1/efs/runs/$run
vm() { ssh -o BatchMode=yes -o ConnectTimeout=15 efs4 "$@"; }
vm "mountpoint -q /data1 && mountpoint -q /data2 && [ -w /data1/efs/runs ] && [ -w /data2/efs/k443 ] && mkdir $d" \
    || gate_fail "efs4: /data1 or /data2 is not mounted and writable; nothing was started"
if ! vm "[ -d $src ]"; then
    git -C "$GATE_ROOT" archive "$full" | vm "mkdir $src && tar -x -C $src" || gate_fail "source copy to efs4 failed"
fi
# efs4 has no shared repository: the commit's file list goes with the run, for the tree check
git -C "$GATE_ROOT" -c core.quotepath=false ls-tree -r "$full" -- Makefile include src deps tests scripts | vm "cat > $d/tree.txt" || gate_fail "file list copy to efs4 failed"
# the line's command and floor, from the commit's own table
vm "cat > $d/run.sh" <<EOF
#!/bin/bash
cd $src || exit 9
C=$c D=$d
export EFS_TRANSPORT=tcp
echo "gate101 p7e tests commit \$C (\$(date +%H:%M)) host efs4 store \$D" | tee -a \$D/log.txt
st=failed rc=1
free() { df --output=avail -B1G \$1 | tail -1; }
if ! EFS_GIT_ID=\$C EFS_GIT_DESCRIBE=\$C EFS_GIT_BRANCH=gate101 make -j4 all > \$D/build.log 2>&1; then
    echo "p7e: build failed (\$D/build.log)" >> \$D/log.txt
elif ! bash scripts/evidence/gate101/gate_hooks.sh tree \$PWD < \$D/tree.txt >> \$D/log.txt 2>&1; then
    echo "p7e: the built tree is not the commit's (\$D/log.txt)" >> \$D/log.txt
elif ! GATE_RELEASE='${GATE_RELEASE:-}' C=\$C bash scripts/evidence/gate101/gate_hooks.sh plain \$PWD/efs-fuse \$PWD/efsd >> \$D/log.txt 2>&1; then
    echo "p7e: the plain build holds fault hooks (\$D/log.txt)" >> \$D/log.txt
elif [ \$(free /data1) -lt 4 ] || [ \$(free /data2) -lt 4 ]; then
    st="NOTRUN less than 4 GiB free on /data1 or /data2" rc=3
else
    cmd=\$(awk -F'\t' '\$5=="k508"{print \$4}' scripts/evidence/gate101/part7-rows.tsv)
    cmd=\${cmd//\{RUNID\}/$run}
    echo "== k508: \$cmd" >> \$D/log.txt
    LD_LIBRARY_PATH=/data1/efs/libfuse/3.18.3/lib timeout -k 30 2400 bash -c "\$cmd" > \$D/k508.out 2>&1
    why=\$(python3 scripts/evidence/gate101/p7_judge.py scripts/evidence/gate101/part7-rows.tsv k508 \$D/k508.out); rc=\$?
    echo "LINE k508 \$why (output \$D/k508.out)" >> \$D/log.txt
    case \$rc in 0) st=passed;; 3) st="NOTRUN \$why";; *) st=failed;; esac
fi
echo "RESULT p7e \$C \$st$tag (rc \$rc, \$(date +%H:%M)) log \$D" | tee -a \$D/result.txt
EOF
vm "screen -dmS gate101-p7e bash $d/run.sh && sleep 2 && screen -ls | grep gate101-p7e" || gate_fail "could not start on efs4"
echo "started: screen gate101-p7e on efs4; result in $d/result.txt on efs4"
