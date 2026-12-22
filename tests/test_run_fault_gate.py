#!/usr/bin/env python3
"""Local self-test of fault-lane dispatch and verdicts using fake commands."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from run_fault_gate import PLAIN, argv_env, command_list, run_commands


class FaultGate(unittest.TestCase):
    def test_order_and_plain_control(self):
        commands = command_list(f"MODE=a python3 a.py --arg\n{PLAIN}\npython3 b.py")
        self.assertEqual(commands, [
            ("MODE=a python3 a.py --arg", "fault"),
            (PLAIN, "plain"),
            ("python3 b.py", "fault"),
        ])
        self.assertEqual(command_list("python3 a.py")[-1], (PLAIN, "plain"))
        with self.assertRaises(ValueError):
            command_list("python3 a.py\npython3 a.py")
        with self.assertRaises(ValueError):
            command_list("")
        with self.assertRaises(ValueError):
            argv_env("TMPDIR=/tmp python3 a.py", {})

    def test_fake_dispatch_and_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logs, mount = root / "logs", root / "mount"
            trees = {kind: root / kind for kind in ("plain", "fault")}
            for path in (logs, mount, *trees.values()):
                path.mkdir()
            for kind, folder in trees.items():
                (folder / "probe.py").write_text(
                    "import os, pathlib, sys\n"
                    "assert pathlib.Path.cwd().name == os.environ['KIND']\n"
                    "assert pathlib.Path(os.environ['TMPDIR']).is_dir()\n"
                    "assert pathlib.Path(os.environ['EFS_STORE_ROOT']).is_dir()\n"
                    "assert pathlib.Path(os.environ['EFS_MOUNT_ROOT']).is_dir()\n"
                    "assert os.environ['CASE'] == sys.argv[1]\n"
                    "if sys.argv[1] in ['77', 'marker']:\n"
                    "    print('probe: NOTRUN (synthetic missing device)')\n"
                    "sys.exit(0 if sys.argv[1] == 'marker' else int(sys.argv[1]))\n"
                )
            envs = {kind: {"KIND": kind} for kind in trees}
            commands = [
                (f"CASE={case} {sys.executable} probe.py {case}",
                 "plain" if case == "0" else "fault")
                for case in ("0", "4", "77", "marker")
            ]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(run_commands(commands, trees, envs, logs, root, mount,
                                              {"plain": 0, "fault": 0}), 1)
            lines = out.getvalue().splitlines()
            self.assertEqual([line.split()[0] for line in lines],
                             ["PASS", "FAIL", "NOTRUN", "NOTRUN", "TOTAL"])
            self.assertIn("synthetic missing device", lines[2])
            self.assertIn("TOTAL 4 PASS=1 FAIL=1 NOTRUN=2", lines[-1])
            self.assertEqual(len(list(logs.iterdir())), 4)

    def test_build_refusal_keeps_every_row(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(run_commands([("python3 a.py", "fault")], {}, {},
                                          Path("/nonexistent"), Path("/nonexistent"), Path("/nonexistent"),
                                          {"fault": 2}), 1)
        self.assertIn("NOTRUN 01 fault python3 a.py", out.getvalue())


if __name__ == "__main__":
    unittest.main()
