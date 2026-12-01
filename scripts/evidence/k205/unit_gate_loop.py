# Compile tests/test_k171_unit_gate.py's harness once and run the binary N times; count failures by message.
import collections, re, subprocess, sys
from pathlib import Path
tree, n, out = Path(sys.argv[1]).resolve(), int(sys.argv[2]), Path(sys.argv[3]).resolve()
test = tree / 'tests/test_k171_unit_gate.py'
src = test.read_text()
head, tail = src.split("with tempfile.TemporaryDirectory(prefix='efs-k171-gate-') as d:\n")
sys.path.insert(0, str(tree / 'tests'))
body = "if True:\n" + tail.replace("    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True, timeout=timeout(20))\n", "")
out.mkdir(parents=True, exist_ok=True)
exec(compile(head + body.replace("if True:\n", "d = %r\nif True:\n" % str(out)), str(test), 'exec'), {'__file__': str(test), '__name__': '__main__'})
bad = collections.Counter()
for _ in range(n):
    try:
        r = subprocess.run([str(out / 'test')], capture_output=True, text=True, timeout=20)
        if r.returncode:
            m = re.search(r'test\.c:\d+: (\w+): Assertion.*', r.stderr)
            bad[m.group(0) if m else 'rc=%d' % r.returncode] += 1
    except subprocess.TimeoutExpired:
        bad['timeout'] += 1
print(tree.name, 'runs', n, 'failed', sum(bad.values()), dict(bad))
