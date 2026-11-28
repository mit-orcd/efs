#!/bin/bash
# K170 rerun on a shared host: bash intel1_run.sh BASE
# BASE/head and BASE/devel are source trees (git archive), BASE/related.txt names tests. Results in
# BASE/out. Every bind() of every test process stays in 18700-18799 (port_confine.c). One runner for the
# unit commands (4 at a time), one for the daemon commands (one at a time), then
# tests/test_k131_rename_open.py alone, three times on each tree, then the K170 tests alone.
base=$1
head=$base/head out=$base/out
export TMPDIR=$base/t
mkdir -p "$TMPDIR" "$out"
export PORTCONF_LO=18700 PORTCONF_HI=18799
confine() { # LOGNAME command...
    local log=$out/ports-$1.log; shift
    env LD_PRELOAD="$base/port_confine.so" PORTCONF_LOG="$log" ASAN_OPTIONS=verify_asan_link_order=0 "$@"
}
gcc -shared -fPIC -O2 -Wall -Werror -o "$base/port_confine.so" "$head/scripts/evidence/k170/port_confine.c" -ldl ||
    { echo "DONE shim failed"; exit 1; }
confine selfcheck python3 - <<'EOF' || { echo "DONE shim selfcheck failed"; exit 1; }
import errno, socket
s = socket.socket(); s.bind(('127.0.0.1', 0)); assert 18700 <= s.getsockname()[1] <= 18799, s.getsockname()
try:
    socket.socket().bind(('127.0.0.1', 17430))
except OSError as e:
    assert e.errno == errno.EACCES, e
else:
    raise SystemExit('17430 was not refused')
EOF
[ "$(wc -l < "$out/ports-selfcheck.log")" = 2 ] || { echo "DONE shim selfcheck did not log"; exit 1; }
for t in head devel; do
    s=$(date +%s)
    make -C "$base/$t" -j8 test-bins > "$out/build-$t.log" 2>&1 || { echo "DONE build-$t failed"; exit 1; }
    echo "build $t $(( $(date +%s) - s ))s"
done
export EFS_BUILD_SECONDS=0
cd "$head" || exit 2
confine smoke timeout 300 python3 tests/test_k188_flush_after_truncate.py > "$out/smoke.log" 2>&1 &&
    grep -q ' efsd ' "$out/ports-smoke.log" || { echo "DONE smoke failed"; tail -5 "$out/smoke.log"; exit 1; }
echo "shim selfcheck and daemon smoke ok"
make -n test-all 2> "$out/enum.log" | grep -v "^make\|^echo\|^#" > cmds.all
python3 scripts/evidence/k170/intel1_subset.py "$base/related.txt" "$out"
printf 'python3 tests/test_k171_close_slow_put.py\n' >> "$out/daemon.txt" # not in the gate yet
awk '/^python3 - <<"EOP"$/{p=1;next} /^EOP$/{p=0} p' scripts/make_test_summary.sh > "$base/runner.py"
for pass in unit:4 daemon:1; do
    name=${pass%:*} jobs=${pass#*:}
    rm -f tmp/fail-*.log summary.txt timings.tsv progress.txt
    mkdir -p tmp
    cp "$out/$name.txt" cmds.txt
    echo "== $name pass, $jobs at a time, load $(cut -d' ' -f1-3 /proc/loadavg)"
    confine "$name" EFS_TEST_JOBS="$jobs" python3 "$base/runner.py"
    cp summary.txt "$out/$name-summary.txt"; cp timings.tsv "$out/$name-timings.tsv"
    for f in tmp/fail-*.log; do [ -e "$f" ] && cp "$f" "$out/$name-$(basename "$f")"; done
    cat "$out/$name-summary.txt"
done
echo "== rename-open alone"
for n in 1 2 3; do
    for t in head devel; do
        load=$(cut -d' ' -f1-3 /proc/loadavg); s=$(date +%s.%N)
        (cd "$base/$t" && confine k131 timeout 600 python3 tests/test_k131_rename_open.py) > "$out/k131-$t-$n.log" 2>&1; r=$?
        printf '%s\t%s\trc=%s\t%.1f s\tload %s\n' "$t" "$n" "$r" "$(echo "$(date +%s.%N) - $s" | bc)" "$load" | tee -a "$out/k131.tsv"
    done
done
echo "== K170 tests alone"
one() { # label command...
    local label=$1 s r; shift; s=$(date +%s.%N)
    confine extra timeout 900 env "$@" > "$out/x-$label.log" 2>&1; r=$?
    printf '%s\t%s\t%.1f\n' "$label" "$r" "$(echo "$(date +%s.%N) - $s" | bc)" | tee -a "$out/extra.tsv"
}
for t in k170_open_flush k170_drain_scratch k170_replay_refusal k171_append_identity; do
    for n in 1 2 3; do one "$t-solo$n" python3 "tests/test_$t.py"; done
    one "$t-asan" EFS_TEST_SANITIZE=1 python3 "tests/test_$t.py"
    one "$t-tsan" EFS_TEST_TSAN=1 python3 "tests/test_$t.py"
done
for m in open_flush drain_scratch replay_delta; do one "$m-mutants" python3 "scripts/evidence/k170/${m}_mutants.py"; done
echo "== replay-refusal as a sanitizer list entry (as is, then with -Wno-tsan under gcc in a copy)"
echo 'k170_replay_refusal|tests/test_k170_replay_refusal.py' > "$base/san.list"
for mode in tsan asan; do one "list-$mode-asis" EFS_SAN_LIST="$base/san.list" EFS_SAN_LOGDIR="$base/t/san-$mode-asis" bash tests/sanitizer_check.sh $mode; done
if python3 - <<'EOF'
from pathlib import Path
p = Path('tests/test_k170_replay_refusal.py'); s = p.read_text()
a = "else ['-Wno-clobbered']) +"
assert s.count(a) == 1
Path('tests/k170_replay_refusal_notsan.py').write_text(s.replace(a, "else ['-Wno-clobbered', '-Wno-tsan']) +"))
EOF
then
    echo 'k170_replay_refusal|tests/k170_replay_refusal_notsan.py' > "$base/san.list"
    one list-tsan-notsan EFS_SAN_LIST="$base/san.list" EFS_SAN_LOGDIR="$base/t/san-tsan-notsan" bash tests/sanitizer_check.sh tsan
    rm -f tests/k170_replay_refusal_notsan.py
else
    echo "SKIPPED list-tsan-notsan: the patch of the test did not apply"
fi
grep -h "PASS\|FAIL\|NOTRUN\|VERDICT" "$out"/x-list-*.log
echo "== ports"
for f in "$out"/ports-*.log; do
    awk -v f="$(basename "$f")" '$5==0 && $4>0 {n++; if (!lo || $4<lo) lo=$4; if ($4>hi) hi=$4} $5!=0 {e[$5]++}
        END {printf "%s: %d binds, %d..%d", f, n, lo, hi; for (k in e) printf ", errno %s x%d", k, e[k]; print ""}' "$f"
done
echo "daemon programs that bound in the unit pass: $(awk '$2 ~ /^efs/' "$out/ports-unit.log" | wc -l)"
echo "selected scripts that set LD_PRELOAD: $(grep -ho 'tests/[A-Za-z0-9_/]*\.py' "$out/unit.txt" "$out/daemon.txt" | sort -u | xargs grep -l LD_PRELOAD | paste -sd' ' -)"
echo "left: $(pgrep -u "$(id -u)" -f "$base/(head|devel)/(tests/faults/)?(efsd|efs-fuse)" | wc -l) daemons, $(grep -c "$base" /proc/mounts) mounts"
sha256sum "$base"/head/{efsd,efs-fuse,tests/faults/efsd} "$base"/devel/{efsd,efs-fuse,tests/faults/efsd} | sed "s|$base/||" > "$out/binaries.sha256"
cat "$out/binaries.sha256"
echo DONE
