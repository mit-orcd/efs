#!/usr/bin/env python3
"""K530: run every advertised option, and require explicit refusal of removed modes."""
from pathlib import Path
import re
import subprocess
import sys

driver = Path(__file__).with_name("test_qualify_driver.py")


def invoke(arg):
    return subprocess.run([sys.executable, str(driver), arg], text=True, capture_output=True,
                          timeout=30)


help_run = invoke("--help")
assert help_run.returncode == 0 and not help_run.stderr, help_run
usage = help_run.stdout.splitlines()[0]
assert usage.startswith("usage: test_qualify_driver.py "), usage
options = set(re.findall(r"(?<!\w)--?[A-Za-z][\w-]*", help_run.stdout)) | {"-h", "--help"}
errors = []
for arg in sorted(options | {"--check-status", "--a13-fifth-only", "--unknown"}):
    run = help_run if arg == "--help" else invoke(arg)
    if arg in {"--check-status", "--a13-fifth-only", "--unknown"}:
        ok = arg not in options and run.returncode == 2 and not run.stdout and run.stderr.strip() == usage
    elif arg in {"-h", "--help"}:
        ok = run.returncode == 0 and run.stdout == help_run.stdout and not run.stderr
    else:
        ok = run.returncode == 0 and "Traceback" not in run.stderr
    if not ok:
        errors.append((arg, run.returncode, (run.stderr or run.stdout).strip().splitlines()[-1:]))
assert not errors, errors
print("PASS K530: all advertised options ran, both retired options and unknown input returned usage")
