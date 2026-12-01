# Which cached image each round of the K217 test leaves, and the K212 writer-image probe, on a scratch copy of the head
# tree run2.sh built ($R/head2) with prints added. Prerequisites in $R: writer_image_probe.py and writer_image_trace.py
# from scripts/evidence/k212. The 61 s wait lets the earlier run's ports leave TIME_WAIT. Cleanup: remove $R.
R=/tmp/efs-k217; L=$R/logs3; D=$HOME/efs-deps/libfuse; mkdir -p $L $R/gtmp
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
T=$R/trace3; cp -a $R/head2 $T && cp $R/writer_image_probe.py $T/scripts/evidence/k212/ && cd $T && python3 $R/writer_image_trace.py || exit 1
make -j16 EFS_GIT_ID=trace3 all tests/faults/efsd tests/faults/fullwait-client tests/faults/mapttl-client > $L/build.log 2>&1; echo "BUILD rc=$?"
mkdir -p $R/gtmp/probe3; TMPDIR=$R/gtmp/probe3 EFS_EVIDENCE_PORTS=19600-19699 timeout 300 python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/k212/writer_image_probe.py > $L/probe.log 2>&1; echo "PROBE rc=$?"; cat $L/probe.log
python3 - <<'P'
p = 'tests/test_k217_dropped_read.py'
s = open(p).read()
a = "        ran = result(os.fsync, fd)\n"
assert s.count(a) == 1
s = s.replace(a, "        print('TRACE', how, [l.split('k212-trace ')[1] for l in w.text().splitlines() if ' ci=2 ' in l and 'k212-trace' in l], flush=True)\n" + a)
open(p, 'w').write(s)
P
sleep 61; mkdir -p $R/gtmp/test3; TMPDIR=$R/gtmp/test3 EFS_EVIDENCE_PORTS=19600-19699 timeout 300 python3 -u scripts/evidence/k185/gate_ports.py tests/test_k217_dropped_read.py > $L/test.log 2>&1; echo "TEST rc=$?"; grep -E '^TRACE|PASS|Error' $L/test.log
echo K217-END3
