#!/usr/bin/env python3
"""K566: the perror() libfuse calls is efs-fuse's, which gives stderr's lock back when its thread is cancelled.

glibc's perror() does not, and the unmount then hangs (test_k566_exit_log_mounted.py). The definition in
src/client/efs_fuse/main.c counts only if the loaded libfuse binds to it: a static libfuse, hidden visibility or a
libfuse that carries its own must fail here.

Run: python3 tests/test_k566_perror_export.py   (NOTRUN 77 off Linux)"""
import os, re, subprocess, sys
from pathlib import Path

FUSE = Path(__file__).resolve().parents[1] / 'efs-fuse'


def main():
    if sys.platform != 'linux':
        print('NOTRUN: needs the Linux dynamic linker')
        return 77
    exported = subprocess.check_output(['nm', '-D', '--defined-only', str(FUSE)], text=True)
    bound = subprocess.run([str(FUSE), '--help-fuse'], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, LD_BIND_NOW='1', LD_DEBUG='bindings')).stderr
    to = re.findall(r"binding file \S*libfuse3\.so\S* \[0\] to (\S+) \[0\]: normal symbol `perror'", bound)
    own = bool(re.search(r' T perror$', exported, re.M))
    ok = own and to and all(Path(t).name == 'efs-fuse' for t in to)
    print(f'{"PASS" if ok else "FAIL"}: efs-fuse {"exports" if own else "does not export"} perror; '
          f'libfuse binds it to {to or "nothing (no dynamic libfuse reference)"}')
    return int(not ok)


if __name__ == '__main__':
    sys.exit(main())
