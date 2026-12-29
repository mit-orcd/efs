"""The shipped `efsd --rebuild-kv` stopped after step N, on a real member store (REBUILD_CUT is compile-time only):
`BINARY MDRAFT N` exits 7 at the stop."""
import subprocess, tempfile
from pathlib import Path

from sanitize_env import cflags, libefs

ROOT = Path(__file__).resolve().parent.parent
CUT = r'''
#include <stdlib.h>
#include <unistd.h>
static int stop_at;
#define REBUILD_CUT(step) do { if ((step) == stop_at) _exit(7); } while (0)
#include "server/kv_rebuild.c"
int main(int argc, char **argv)
{
    char err[512];
    stop_at = atoi(argv[2]);
    return efs_kv_rebuild(argv[1], err, sizeof(err));
}
'''


def build_cut(tmp=None):
    d = Path(tempfile.mkdtemp(prefix='efs-k548-cut-', dir=tmp))
    (d / 'cut.c').write_text(CUT)
    subprocess.run(['cc', '-std=gnu11', '-w', *cflags(), '-I', str(ROOT / 'include'), '-I', str(ROOT / 'src'),
                    '-I', str(ROOT / 'src/common'), str(d / 'cut.c'), libefs(), '-lpthread', '-o', str(d / 'cut')],
                   check=True)
    return str(d / 'cut')
