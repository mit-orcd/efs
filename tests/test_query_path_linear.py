#!/usr/bin/env python3
"""Source-extracted disk path: linear copies and preserved partial error paths.

Uses review3_cost_probe.path_probe() only for its C counter/type fixture; its
diagnostic main and operation expectations are deliberately discarded.
"""
import argparse
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, default=root/'src/meta/query_disk.c')
args = parser.parse_args()
spec = importlib.util.spec_from_file_location('review3', root/'scripts/evidence/efficiency/review3_cost_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
# Reuse the review's real name-entry types and instrumented copy fixture.
source = probe.path_probe().split('int main(void) {')[0]
original = probe.function((root/'src/meta/query_disk.c').read_text(), 'int efs_query_disk_path(')
source = source.replace(original, probe.function(args.source.read_text(), 'int efs_query_disk_path('))
start = source.index('static int efs_query_disk_link(')
end = source.index('static void *count_move', start)
source = source[:start] + r'''
static int mode, failure;
static int efs_query_disk_link(const struct efs_query_disk *d, efs_ino_t ino,
                               struct efs_name_entry *e) {
    (void)d; links++;
    if (failure && ino == 3) return failure;
    if (ino <= 1) return EFS_ERR_NOT_FOUND;
    memset(e, 0, sizeof(*e)); e->parent = (mode == 2 || mode == 4) ? ino : ino - 1;
    strcpy(e->name, mode == 4 ? "" : mode == 3 ? (ino == 4 ? "leaf" : ino == 3 ? "" : "x") : mode == 1 ? (ino == 4 ? "leaf" : ino == 3 ? "middle" : "x") : "a");
    return EFS_OK;
}
''' + source[end:] + r'''
static void check(struct efs_query_disk *d, uint64_t dir, uint64_t root,
                  size_t cap, int rc, const char *expected) {
    char buf[EFS_MAX_PATH+2]; memset(buf,0x5a,sizeof(buf));
    links=moves=moved=copied=0;
    assert(efs_query_disk_path(d,dir,root,buf+1,cap)==rc);
    assert(!strcmp(buf+1,expected));
    assert(buf[0]==0x5a && buf[cap+1]==0x5a);
}
int main(void) {
    struct efs_query_disk d={.count=2049};
    char buf[EFS_MAX_PATH+2]; memset(buf,0x5a,sizeof(buf));
    assert(efs_query_disk_path(&d,1,1,NULL,1)==EFS_ERR_INVAL);
    assert(efs_query_disk_path(&d,1,1,buf,0)==EFS_ERR_INVAL && buf[0]==0x5a);
    check(&d,1,1,1,EFS_OK,""); assert(!links);
    mode=1;
    check(&d,4,1,14,EFS_OK,"x/middle/leaf");
    check(&d,4,1,13,EFS_ERR_NAMETOOLONG,"middle/leaf");
    check(&d,4,1,12,EFS_ERR_NAMETOOLONG,"middle/leaf");
    check(&d,4,1,5,EFS_ERR_NAMETOOLONG,"leaf");
    check(&d,4,1,4,EFS_ERR_NAMETOOLONG,"");
    failure=EFS_ERR_NOT_FOUND; check(&d,4,1,64,failure,"leaf"); assert(links==2);
    failure=EFS_ERR_IO; check(&d,4,1,64,failure,"leaf");
    failure=EFS_ERR_PROTO; check(&d,4,1,64,failure,"leaf");
    failure=0; mode=3; check(&d,4,1,8,EFS_OK,"x//leaf");
    mode=2; d.count=2;
    check(&d,4,1,64,EFS_ERR_PROTO,"a/a/a"); assert(links==3);
    d.count=0; check(&d,4,1,64,EFS_ERR_PROTO,"a"); assert(links==1);
    mode=4; check(&d,4,1,1,EFS_ERR_PROTO,""); assert(links==1);
    mode=0; d.count=2049;
    links=moves=moved=copied=0;
    assert(efs_query_disk_path(&d,2049,1,buf+1,EFS_MAX_PATH)==EFS_OK);
    assert(strlen(buf+1)==4095 && links==2048);
    for(unsigned i=0;i<4095;i++)assert(buf[i+1]==(i%2?'/':'a'));
    assert(buf[0]==0x5a && buf[EFS_MAX_PATH+1]==0x5a);
    printf("path bytes=4096 links=%llu moved=%llu copied=%llu\n",links,moved,copied);
    fflush(stdout);
    assert(moved+copied<=2*EFS_MAX_PATH);
    check(&d,2049,1,4095,EFS_ERR_NAMETOOLONG,buf+3);
    puts("disk path linear/contract PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-query-path-') as directory:
    work = Path(directory)
    c = work/'path.c'
    c.write_text(source)
    binary = work/'path'
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=c11', '-O0', '-g',
                   '-Wall', '-Wextra', '-Werror', '-I'+str(root/'include')] + cflags() +
                   [str(c), '-o', str(binary)], check=True)
    subprocess.run(wrap()+[str(binary)], check=True, timeout=10)
