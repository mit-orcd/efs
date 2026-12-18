#!/usr/bin/env python3
"""A fresh-fold oracle must reject silent fallback in real dirty-path coverage."""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from pathlib import Path
import os
import subprocess
import tempfile
root = Path(__file__).resolve().parents[1]
source = (root/'src/meta/query_disk.c').read_text()
call = 'if(!rc && old)rc=incremental_build(d,(struct efs_query_disk *)old);'
assert source.count(call) == 1
mutant = source.replace(call, 'if(!rc && old)rc=INCREMENTAL_FULL;')
test_source = (root/'tests/test_query_disk_io.c').read_text()
assert test_source.count('int main(') == 1
test_source = test_source[:test_source.index('int main(')] + '''int main(void)
{
    dirty_incremental_test(1);
    return failures?1:0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-dirty-fallback-') as directory:
    work = Path(directory)
    (work/'src/meta').mkdir(parents=True)
    (work/'tests').mkdir()
    (work/'src/meta/query_disk.c').write_text(mutant)
    test = work/'tests/test_query_disk_io.c'
    test.write_text(test_source)
    binary = work/'negative'
    command = [os.environ.get('CC', 'cc'), '-O1', '-g', '-std=gnu11',
               '-D_GNU_SOURCE', '-I'+str(root/'include'), '-I'+str(root/'src/meta'),
               '-I'+str(root/'src/common'), '-I'+str(root/'deps/blake3'), '-I'+str(root), '-I'+str(root/'tests'),
               str(test), libefs(), '-lpthread', '-lm', '-ldl', '-libverbs',
               '-o', str(binary)]
    subprocess.run(command, check=True, capture_output=True)
    result = subprocess.run([str(binary)], env=dict(os.environ, TMPDIR=str(work)), capture_output=True, timeout=120)
    assert result.returncode != 0, 'forced full rebuild passed incremental path oracle'
    assert b'efs_query_disk_refolded(next)<next->count' in result.stderr, result.stderr[-2000:]
print('dirty incremental negative control: silent full fallback rejected PASS')
