#!/usr/bin/env python3
"""The mount's publication identity: the production efs_client_publication_id()."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
text=(root/'src/client/inode_rpc.c').read_text()
a=text.index('int efs_client_publication_id(')
identity=text[a:text.index('\n}',a)+2]
source=r'''
#include "efs/publication.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
static struct {uint8_t opid_uuid[EFS_OPID_UUID_LEN];uint32_t opid_epoch;} g_client;
static void opid_seed_locked(void){g_client.opid_uuid[0]=1;g_client.opid_epoch=1;}
''' + identity + r'''
int main(void)
{
    struct efs_opid id,expected={0};memset(&id,0xa5,sizeof(id));
    expected.client_uuid[0]=1;expected.session_epoch=1;expected.seq=77;
    assert(efs_client_publication_id(77,&id)==EFS_OK && !memcmp(&id,&expected,sizeof(id)));
    assert(efs_client_publication_id(0,&id)==EFS_ERR_INVAL);
    assert(efs_client_publication_id(1,NULL)==EFS_ERR_INVAL);
    puts("publication identity: PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-publication-id-') as d:
    p=Path(d)/'test.c';p.write_text(source)
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include')]
    subprocess.run(cmd+[str(p),'-pthread','-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
