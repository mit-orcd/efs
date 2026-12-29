#!/usr/bin/env python3
"""K416: every harness that links libefs.a (through sanitize_env.libefs()) runs against the fault-built library.

make test-fault-units passes the fault libefs.a (tests/faults/units/libefs.a, EFS_FAULTS=1). Each harness runs
once with EFS_TEST_LIBEFS set to it and must exit 0 and report on stderr that it linked that library. A harness
that fails there for a reason of its own (it asserts plain-build behaviour) is in SKIP with its reason; the reasons
are checked by tests/test_make_test_recipe.py. Usage: test_fault_linked.py LIBEFS  (run with the repo root as cwd)."""
import ast, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {
    'tests/test_faults_env_ignored.py': 'asserts that a build without EFS_FAULTS has no fault hooks (efsd, efs-fuse, '
                                        'efs_faults_env_ignored returns 0): plain-build behaviour, the fault build is the wrong library',
    'tests/k102_cluster.py': 'shared helper of tests/test_k102_join_*.py, not a harness: run alone it does and links nothing',
    'tests/k548_cut.py': 'shared helper of tests/test_k548_three.py and test_k548_mounted.py, not a harness: run alone it does and links nothing',
}


def links_libefs(path):
    """True when the harness imports libefs from sanitize_env at module level and calls it (AST, not text)."""
    tree = ast.parse(path.read_text(errors='replace'), str(path))
    imported = any(isinstance(n, ast.ImportFrom) and n.module == 'sanitize_env' and any(a.name == 'libefs' for a in n.names)
                   for n in tree.body)
    called = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'libefs' for n in ast.walk(tree))
    return imported and called


def linked_harnesses():
    return [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / 'tests').glob('*.py'))
            if not p.name.startswith('.') and links_libefs(p)]   # ._ files are macOS AppleDouble copies


def main(argv):
    if len(argv) != 2:
        print(__doc__.splitlines()[-1], file=sys.stderr)
        return 2
    lib = Path(argv[1]).resolve()
    if not lib.is_file():
        print('fault-linked: %s does not exist (run make test-fault-units with EFS_FAULTS=1 libefs.a built)' % lib)
        return 2
    names = linked_harnesses()
    failed = []
    for name in names:
        if name in SKIP:
            print("excluded, covered by 1b's plain control: %s: %s" % (name, SKIP[name]))
            continue
        env = dict(os.environ, EFS_TEST_LIBEFS=str(lib))
        t0 = time.time()
        r = subprocess.run([sys.executable, name], cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
        secs = time.time() - t0
        linked = ('libefs: linking %s' % lib) in r.stderr
        ok = r.returncode == 0 and linked
        print('%s %s %.1f s rc=%d linked=%s' % ('PASS' if ok else 'FAIL', name, secs, r.returncode, lib if linked else 'NOT REPORTED'))
        if not ok:
            failed.append(name)
            print((r.stdout + r.stderr)[-1500:])
    skipped = len(set(SKIP) & set(names))
    print('fault-linked: %d harnesses link libefs.a, %d skipped, %d run against %s, %d failed'
          % (len(names), skipped, len(names) - skipped, lib, len(failed)))
    if failed:
        print('fault-linked FAIL: %s' % ', '.join(failed))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
