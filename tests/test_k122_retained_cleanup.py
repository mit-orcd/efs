"""Check the primary error and complete retirement after a held REPORT fails."""
from pathlib import Path
import os
import subprocess
import sys

fixture = Path(__file__).with_name("test_k122_retained.py")
run = subprocess.run(
    [sys.executable, "-u", str(fixture)],
    env=dict(os.environ, K122_RETAINED_CASE="cleanup-failure"),
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
print(run.stdout, end="")
assert run.returncode == 1, run.returncode
# store_root.py names each kept store after the traceback (atexit): the traceback's last line is the one before those.
lines = run.stdout.rstrip().splitlines()
while lines and lines[-1].startswith("kept store "):
    lines.pop()
assert lines and lines[-1] == "AssertionError: controlled failure while the final close REPORT is held", lines[-1:]
assert any(
    line.startswith("retained fixture ")
    and line.endswith("live worker False members [] cleanup errors []")
    for line in run.stdout.splitlines()
)
