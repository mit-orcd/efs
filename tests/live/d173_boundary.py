"""D173. Offline node persistence, rejoin and concurrent metadata heartbeats.

One Linux x86 test host, no daemon, port or mount. Keep the executable,
tables and transcript under EFS_STORE_ROOT/d173-boundary-*. Limit 180 s.
"""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from sanitize_env import cflags, timeout, wrap  # noqa: E402
from store_root import store_root  # noqa: E402


def main():
    work = Path(tempfile.mkdtemp(prefix='d173-boundary-', dir=store_root()))
    print('kept', work, flush=True)
    exe = work / 'boundary'
    sources = ['src/server/' + name + '.c' for name in
               ('cluster_nodes', 'meta_nodes', 'meta_rejoin', 'cluster', 'server_health', 'storage_none')]
    # Link the product translation units with only the test's transport
    # and Raft endpoints. Never link any networking or file-store library.
    cc = shlex.split(os.environ.get('CC', 'cc'))
    build = [*cc, '-std=gnu99', '-D_GNU_SOURCE', '-O1', '-g', '-Wall', '-Wextra',
             '-Iinclude', '-Isrc/common', '-Isrc/server', '-Ideps/blake3',
             '-ffunction-sections', '-fdata-sections', *cflags(),
             'tests/live/d173_boundary.c', *sources, '-Wl,--gc-sections', '-pthread', '-o', exe]
    env = dict(os.environ, TMPDIR=str(work))
    print(shlex.join(map(str, build)), flush=True)
    subprocess.run(build, cwd=ROOT, env=env, timeout=120, check=True)
    with (work / 'check.log').open('xb') as log:
        result = subprocess.run([*wrap(), str(exe)], cwd=work, env=env,
                                stdout=log, stderr=subprocess.STDOUT, timeout=timeout(10))
    text = (work / 'check.log').read_text(errors='replace')
    print(text, end='')
    result.check_returncode()
    if 'D173 offline boundary PASS' not in text.splitlines():
        print('NOTRUN missing boundary completion marker')
        return 77
    return 0


if __name__ == '__main__':
    sys.exit(main())
