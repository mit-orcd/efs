#!/usr/bin/env python3
"""Portable U1 apply-guard probe; not mounted replacement proof.

Compile the complete production late_image function with ticket-read boundary
adapters. --observe requires the pinned defect; default requires safe refusal.
Retain generated source, binary, commands, results and SHA256SUMS outside Git.
No full apply, stage, receipt, durability or REPORT-retry claim is made here.
"""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
from sanitize_env import cflags, wrap


def extract(source):
    start = source.index('static int late_image(')
    end = source.index('\n}\n', start) + 3
    return source[start:end]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', type=Path, default=ROOT / 'src/meta/meta_apply/publish.c')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--observe', action='store_true')
    args = ap.parse_args()
    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        ap.error('--out must be outside the Git checkout')
    out.mkdir(parents=True, exist_ok=False)
    source = args.source.read_text()
    production = extract(source)
    code = r'''
#include "efs/put_ticket.h"
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static uint64_t admission_stamp, byte_order;
static int read_error;
static int efs_put_ticket_from_pub_adapter(const struct efs_meta_pub *p,struct efs_put_ticket *t)
{ memset(t,0,sizeof(*t));t->id=p->put_id;return EFS_OK; }
static int efs_put_ticket_admit_stamp_adapter(struct efs_kv *kv,const struct efs_put_ticket *t,uint64_t *s)
{ (void)kv;(void)t;*s=admission_stamp;return read_error; }
static int efs_put_ticket_order_adapter(struct efs_kv *kv,const struct efs_put_ticket *t,uint64_t *s)
{ (void)kv;(void)t;*s=byte_order;return read_error; }
#define efs_put_ticket_from_pub efs_put_ticket_from_pub_adapter
#define efs_put_ticket_admit_stamp efs_put_ticket_admit_stamp_adapter
#define efs_put_ticket_order efs_put_ticket_order_adapter
''' + production + r'''
/* Event ordering, no sleeps: detach old bytes; hold before their admission;
 * publish the newer image at the adapter boundary; admit/release the old copy.
 * The guard is production; publication/bytes below model its caller boundary. */
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static int detached, release_old, old_rc;
static struct efs_meta_pub old;
static struct efs_meta_chunk committed;
static unsigned char exact[64];
static void *late_copy(void *unused)
{
    (void)unused;
    unsigned char snapshot[64];memset(snapshot,'A',sizeof(snapshot));
    pthread_mutex_lock(&mu);detached=1;pthread_cond_broadcast(&cv);
    while(!release_old)pthread_cond_wait(&cv,&mu);
    /* The old ticket was admitted AFTER the newer commit. A stamp-only
     * fallback therefore cannot distinguish it either (equal stamps). */
    admission_stamp=committed.image_stamp;
    old_rc=late_image(NULL,&old,&committed);
    if(!old_rc)memcpy(exact,snapshot,sizeof(exact));
    pthread_mutex_unlock(&mu);return NULL;
}
static int check(int condition,const char *what)
{ if(!condition){fprintf(stderr,"FAIL %s\n",what);return 1;}return 0; }
int main(int argc,char **argv)
{
    int observe=argc==2&&!strcmp(argv[1],"observe"),fail=0;
    /* Missing/current zero is incomparable in either direction. Tickets
     * deliberately claim the opposite byte ordering: old seq101 > new100. */
    for(int reverse=0;reverse<2;reverse++) {
        memset(&old,0,sizeof(old));memset(&committed,0,sizeof(committed));
        old.ticketed=1;old.put_id.client_uuid[0]=93;
        old.put_id.session_epoch=1;old.put_id.seq=101;
        committed.image_owner=old.put_id;committed.image_owner.seq=100;
        committed.image_stamp=7;committed.image_order=reverse?20:0;
        byte_order=reverse?0:10;read_error=0;detached=release_old=0;
        pthread_t thread;if(pthread_create(&thread,NULL,late_copy,NULL))return 2;
        pthread_mutex_lock(&mu);while(!detached)pthread_cond_wait(&cv,&mu);
        memset(exact,'B',sizeof(exact));release_old=1;pthread_cond_broadcast(&cv);
        pthread_mutex_unlock(&mu);if(pthread_join(thread,NULL))return 2;
        int newer=1;for(unsigned i=0;i<sizeof(exact);i++)if(exact[i]!='B')newer=0;
        printf("mixed reverse=%d old_rc=%d exact_newer=%d\n",reverse,old_rc,newer);
        fail|=check(observe?(old_rc==0&&!newer):(old_rc==1&&newer),
                    observe?"baseline must expose incomparable fallback":"old copy must be refused with exact newer bytes");
    }
    /* Both-real must order bytes, not admission. Legitimate progress with
     * a later byte order must remain possible. Cross-session admission and
     * ticket lookup failures retain existing semantics. */
    committed.image_order=20;byte_order=10;admission_stamp=7;
    fail|=check(late_image(NULL,&old,&committed)==1,"real older order refused");
    byte_order=30;
    fail|=check(late_image(NULL,&old,&committed)==0,"real later order progresses");
    old.put_id.client_uuid[0]=94;byte_order=0;admission_stamp=6;
    fail|=check(late_image(NULL,&old,&committed)==1,"foreign old stamp refused");
    admission_stamp=7;
    fail|=check(late_image(NULL,&old,&committed)==0,"foreign current stamp progresses");
    read_error=EFS_ERR_IO;
    fail|=check(late_image(NULL,&old,&committed)==EFS_ERR_IO,"lookup error fails closed");
    return fail;
}
'''
    c = out / 'probe.c'
    c.write_text(code)
    binary = out / 'probe'
    cmd = shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
        '-I' + str(ROOT / 'include'), str(c), '-o', str(binary)]
    run = wrap() + [str(binary)] + (['observe'] if args.observe else [])
    (out / 'commands.json').write_text(json.dumps({'compile': cmd, 'run': run}, indent=2) + '\n')
    (out / 'identity.json').write_text(json.dumps({
        'head': subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
        'source_path': str(args.source.resolve()),
        'source_sha256': hashlib.sha256(args.source.read_bytes()).hexdigest(),
        'extracted_sha256': hashlib.sha256(production.encode()).hexdigest(),
        'platform': platform.platform(),
        'compiler': subprocess.check_output(shlex.split(os.environ.get('CC', 'cc')) + ['--version'], text=True),
        'sanitize_flags': cflags(),
        'observe': args.observe,
        'driver_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}, indent=2) + '\n')
    with (out / 'compile.log').open('w') as log:
        built = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
    result = {'compile': built.returncode, 'run': None}
    if built.returncode == 0:
        with (out / 'run.log').open('w') as log:
            try:
                result['run'] = subprocess.run(run, stdout=log, stderr=subprocess.STDOUT, timeout=10).returncode
            except subprocess.TimeoutExpired:
                result['run'] = 'TIMEOUT'  # diagnostic only; never a mutant kill
    (out / 'exit.json').write_text(json.dumps(result, indent=2) + '\n')
    (out / 'SHA256SUMS').write_text(''.join(
        hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
        for p in sorted(out.iterdir()) if p.is_file() and p.name != 'SHA256SUMS'))
    print(json.dumps(result))
    return built.returncode or (124 if result['run'] == 'TIMEOUT' else result['run'])


if __name__ == '__main__':
    sys.exit(main())
