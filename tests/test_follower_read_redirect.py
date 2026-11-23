#!/usr/bin/env python3
"""Follower redirect contract through compiled production owner interfaces.

A peer that answered NOT_PRIMARY (not the leader, or stopping) is never the hint the caller gets
back; the harness must refuse the read proof without that rule (mutant below).
"""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
RULE = ("if (rc == EFS_ERR_NOT_PRIMARY && leader_hint)\n"
        "                *leader_hint = rhint;")


def build(tmp, name, proof):
    binary = Path(tmp) / name
    subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
        "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-pthread",
        "-I" + str(root / "include"), "-I" + str(root / "src/server"),
        "-include", str(root / "tests/read_proof_wait_probe.h"),
        str(root / "tests/test_read_proof.c"), str(proof),
        str(root / "src/server/group_view.c"), "-o", str(binary)], check=True)
    return binary


with tempfile.TemporaryDirectory(prefix="efs-read-redirect-") as tmp:
    binary = build(tmp, "read-proof", root / "src/server/read_proof.c")
    subprocess.run([str(binary), "test_follower_redirect_and_failure_matrix"],
                   check=True, timeout=10)
    src = (root / "src/server/read_proof.c").read_text()
    assert src.count(RULE) == 1, "mutant anchor missing"
    mutant = Path(tmp) / "read_proof_mutant.c"
    mutant.write_text(src.replace(RULE, "(void)rhint;"))
    bad = build(tmp, "read-proof-mutant", mutant)
    assert subprocess.run([str(bad), "test_follower_redirect_and_failure_matrix"],
                          timeout=10).returncode != 0, "refusing peer as hint: mutant not refused"
print("follower redirect: real owner authority, hint validation, refusing peer never the hint, error and null-output matrix PASS")
