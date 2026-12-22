#!/usr/bin/env python3
"""Run G part 2 in fresh private fault and plain trees."""
import argparse
from collections import Counter
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import time


PLAIN = "python3 tests/test_faults_env_ignored.py"
PLAIN_TEST = "tests/test_faults_env_ignored.py"
NOTRUN = re.compile(r"^(?:[^:\n]+:\s*)?NOTRUN(?:\s*[:(]|\s|$)")


def command_list(text):
    result = []
    seen = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        words = shlex.split(line)
        if tuple(words) in seen:
            raise ValueError(f"duplicate gate command: {line}")
        seen.add(tuple(words))
        result.append((line, "plain" if PLAIN_TEST in words else "fault"))
    if not result:
        raise ValueError("fault-gate list is empty")
    if not any(tree == "plain" for _, tree in result):
        result.append((PLAIN, "plain"))
    return result


def argv_env(command, defaults):
    words = shlex.split(command)
    env = defaults.copy()
    while words and re.match(r"^[A-Za-z_][A-Za-z_0-9]*=", words[0]):
        key, value = words.pop(0).split("=", 1)
        if key in ("TMPDIR", "EFS_STORE_ROOT", "EFS_MOUNT_ROOT", "EFS_FAULTS"):
            raise ValueError(f"command may not override lane setting {key}")
        env[key] = value
    if not words or any(word in ("|", "||", "&&", ";", ">", "<", "&") for word in words):
        raise ValueError(f"expected a direct command: {command}")
    return words, env


def list_from(tree):
    output = subprocess.check_output(
        [sys.executable, "tests/test_fault_gate_list.py", "--list"], cwd=tree, text=True
    )
    return command_list(output)


def run_log(argv, tree, env, path):
    with path.open("xb") as log:
        try:
            return subprocess.run(argv, cwd=tree, env=env, stdout=log,
                                  stderr=subprocess.STDOUT, check=False).returncode
        except OSError as error:
            log.write(f"could not start command: {error}\n".encode())
            return 1


def classify(rc, path):
    marker = next((line for line in path.read_text(errors="replace").splitlines()
                   if NOTRUN.match(line.strip())), "")
    if rc == 77 or (rc == 0 and marker):
        return "NOTRUN", marker.strip() or "exit 77 (no reason printed)"
    if rc != 0:
        return "FAIL", f"exit {rc}"
    return "PASS", "exit 0"


def run_commands(commands, trees, defaults, logs, root, mount, builds):
    counts = Counter()
    for number, (command, variant) in enumerate(commands, 1):
        elapsed = time.monotonic()
        path = logs / f"{number:02d}.log"
        if builds[variant]:
            result, reason = "NOTRUN", f"{variant} build or preflight failed ({variant}-build.log)"
        else:
            cell = root / f"c{number:02d}"
            cell.mkdir()
            env = defaults[variant].copy()
            for key, directory in (
                ("TMPDIR", cell / "t"),
                ("EFS_STORE_ROOT", cell / "s"),
                ("EFS_MOUNT_ROOT", mount / f"c{number:02d}"),
            ):
                directory.mkdir()
                env[key] = str(directory)
            try:
                argv, env = argv_env(command, env)
                result, reason = classify(run_log(argv, trees[variant], env, path), path)
            except ValueError as error:
                result, reason = "FAIL", str(error)
        counts[result] += 1
        shown_log = path.name if path.exists() else f"{variant}-build.log"
        print(f"{result} {number:02d} {variant} {command} ({reason}, "
              f"{time.monotonic() - elapsed:.2f}s, {shown_log})", flush=True)
    print(f"TOTAL {len(commands)} PASS={counts['PASS']} FAIL={counts['FAIL']} "
          f"NOTRUN={counts['NOTRUN']}", flush=True)
    if any(builds.values()) or counts["FAIL"]:
        return 1
    return 3 if counts["NOTRUN"] else 0


def make_value(tree, variable, env):
    return subprocess.check_output(
        ["make", "-s", "-f", "Makefile", "-f", "-", f"print-{variable}"],
        input="print-%: ; @echo '$($*)'\n", cwd=tree, env=env, text=True
    ).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1],
                        help="list source for dry run")
    parser.add_argument("--archive", type=Path, help="pinned git archive (.tar or .tar.gz)")
    parser.add_argument("--commit", help="full pinned source commit")
    parser.add_argument("--run-dir", type=Path, help="fresh child of the assigned store root")
    parser.add_argument("--mount-dir", type=Path, help="fresh child of the assigned mount root")
    parser.add_argument("--work-dir", type=Path, help="fresh scratch child for build trees and logs")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    if args.dry_run:
        commands = list_from(args.source)
        print("BUILD fault: make fault-gate-bins")
        print("BUILD plain: make EFS_FAULTS=0 libefs.a")
        for n, (command, tree) in enumerate(commands, 1):
            print(f"{n:02d} {tree} {command}")
        print(f"TOTAL {len(commands)} planned")
        return 0
    if (not args.archive or not args.run_dir or not args.mount_dir or not args.work_dir
            or not re.fullmatch(r"[a-f0-9]{40}", args.commit or "") or args.jobs < 1):
        parser.error("execution requires --archive, full --commit, fresh --run-dir, --mount-dir and --work-dir")
    root, mount = args.run_dir.absolute(), args.mount_dir.absolute()
    work = args.work_dir.absolute()
    if any(path.exists() or path.is_symlink() for path in (root, mount, work)):
        parser.error("run, mount and build directories must be fresh")
    archive = args.archive.resolve(strict=True)
    with tarfile.open(archive) as snapshot:
        if snapshot.pax_headers.get("comment") != args.commit:
            parser.error("git archive commit does not match --commit")
    if str(root).startswith("/data1/efs/runs/") and mount != Path("/data1/efs/mounts") / root.name:
        parser.error("this host layout requires the run name to match under /data1/efs/mounts")
    root.mkdir()
    mount.mkdir()
    work.mkdir()
    logs = work / "logs"
    logs.mkdir()
    trees = {variant: work / variant for variant in ("fault", "plain")}
    for tree in trees.values():
        tree.mkdir()
        subprocess.run(["tar", "-xf", str(archive), "-C", str(tree)], check=True)
    commands = list_from(trees["fault"])
    print(f"COMMIT {args.commit} ARCHIVE {archive} RUN {root} MOUNTS {mount}", flush=True)
    env = os.environ.copy()
    for key in ("EFS_FAULTS", "EFS_TEST_LIBEFS", "MAKEFLAGS", "MFLAGS"):
        env.pop(key, None)
    env["EFS_GIT_ID"] = args.commit[:12]
    env["EFS_GIT_BRANCH"] = "fault-gate"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    defaults = {"fault": env.copy(), "plain": env.copy()}
    builds = {
        "fault": run_log(["make", f"-j{args.jobs}", "fault-gate-bins"],
                         trees["fault"], env, logs / "fault-build.log"),
        "plain": run_log(["make", f"-j{args.jobs}", "EFS_FAULTS=0", "libefs.a"],
                         trees["plain"], env, logs / "plain-build.log"),
    }
    if not builds["fault"]:
        try:
            for name, variable in (("K416_CC", "CC"), ("K416_CPPFLAGS", "K416_CPPFLAGS")):
                defaults["fault"][name] = make_value(trees["fault"], variable, env)
                if not defaults["fault"][name]:
                    raise ValueError(f"Makefile did not define {variable}")
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            builds["fault"] = 1
            print(f"Fault build exports unavailable: {error}", file=sys.stderr)
    return run_commands(commands, trees, defaults, logs, root, mount, builds)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(f"FAIL fault-gate setup: {error}", file=sys.stderr)
        sys.exit(1)
