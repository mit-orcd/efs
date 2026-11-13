#!/usr/bin/env python3
"""Follower redirect contract through compiled production owner interfaces."""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="efs-read-redirect-") as tmp:
    binary = Path(tmp) / "read-proof"
    subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
        "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-pthread",
        "-I" + str(root / "include"), "-I" + str(root / "src/server"),
        "-include", str(root / "tests/read_proof_wait_probe.h"),
        str(root / "tests/test_read_proof.c"), str(root / "src/server/read_proof.c"),
        str(root / "src/server/group_view.c"), "-o", str(binary)], check=True)
    subprocess.run([str(binary), "test_follower_redirect_and_failure_matrix"],
                   check=True, timeout=10)
print("follower redirect: real owner authority, hint validation, error and null-output matrix PASS")
