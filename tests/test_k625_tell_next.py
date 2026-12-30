#!/usr/bin/env python3
"""K625: the give-back's reason=mark exit runs after the last release has closed every description, when no writeback
error node of the file is left. The next open()'s fsync() must still hear the loss, once.

Sliced: the production error registry with wb_error_tell_next(), and the descriptor open/close/sync, from the K403
unit's source."""
from pathlib import Path
import os, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
k403 = (root / 'tests/test_k403_discard_unit.py').read_text()
ns = {'__file__': str(root / 'tests/test_k403_discard_unit.py')}
exec(k403.split('with tempfile.TemporaryDirectory')[0], ns)
source = ns['source']
assert 'static void wb_error_tell_next(efs_ino_t ino)\n{' in source, 'the K403 registry slice no longer holds it'
assert 'int main(void) {\n    if(unseen())' in source
source = source.replace('int main(void) {\n    if(unseen())', 'int k403_main(void) {\n    if(unseen())')
source += r'''
int main(void) {
    struct fuse_file_info d={0};
    assert(!efs_file_open(&d,71));
    efs_file_close(&d);             /* the last release: the node goes with the last description */
    wb_error_tell_next(71);
    assert(!efs_file_open(&d,71));
    int first=efs_file_sync_error(&d,71,0,EFS_OK);
    printf("K625 tell next: fsync() after the reopen=%d (EIO %d)\n",first,EFS_ERR_IO);
    if(first!=EFS_ERR_IO){puts("K625 tell next FAIL: the loss is told to nobody");return 1;}
    assert(efs_file_sync_error(&d,71,0,EFS_OK)==EFS_OK);
    efs_file_close(&d);
    puts("K625 tell next PASS: a later open hears the loss once");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k625t-') as directory:
    path = Path(directory) / 'test.c'
    path.write_text(source)
    command = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                                                         '-pthread', '-I' + str(root / 'include')]
    command += ['-DARG_AT=' + (',owed' if 'wb_error_record_discarded(efs_ino_t ino, uint64_t' in ns['w'] else ''),
                '-DHAS_HELPER=%d' % ns['HELPER'], '-DHAS_FORGET=%d' % ('efs_wb_error_forget(' in ns['w']),
                '-Wno-unused-function'] + shlex.split(os.environ.get('WB_RUNTIME_CFLAGS', ''))
    subprocess.run(command + [str(path), '-o', str(path.with_suffix(''))], check=True)
    raise SystemExit(subprocess.run([str(path.with_suffix(''))]).returncode)
