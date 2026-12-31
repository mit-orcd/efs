#!/usr/bin/env python3
"""K548: `efsd --rebuild-kv`. One case per cut of the command (src/server/kv_rebuild.c): the server's refusal holds,
and running the command again ends in the same disk state as an uninterrupted run. Then its refusals. The live arm
runs a real efsd against the marker and the store lock; it needs a built efsd and EFS_STORE_ROOT (else NOTRUN)."""
import os
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from sanitize_env import cflags, libefs, timeout, wrap

root = Path(__file__).resolve().parents[1]
HARNESS = r'''
#include <stdlib.h>
#include <unistd.h>
static int g_cut;
#define REBUILD_CUT(step) do { if (g_cut == (step)) _exit(40); } while (0)
#include "server/kv_rebuild.c"
#include <assert.h>
#include <sys/wait.h>

int efs_log_timestamps_enabled(void) { return 0; }

static char md[EFS_MAX_PATH];

static const char *at(const char *name)
{
    static char p[4][EFS_MAX_PATH];
    static int i;
    i = (i + 1) % 4;
    snprintf(p[i], EFS_MAX_PATH, "%s/%s", md, name);
    return p[i];
}

static void touch(const char *name)
{
    int fd = open(at(name), O_WRONLY | O_CREAT, 0600);
    assert(fd >= 0);
    close(fd);
}

static struct efs_kv *open_kv(const char *name)
{
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC};
    struct efs_kv *kv = efs_kv_lsm_open(at(name), &cfg);
    assert(kv);
    return kv;
}

/* A member's store: an engine holding one row, both applied files, an identity. */
static void member(const char *work, const char *name)
{
    snprintf(md, sizeof(md), "%s/%s", work, name);
    assert(mkdir(md, 0755) == 0);
    touch("identity.bin");
    touch("applied.0");
    touch("applied.2");
    struct efs_kv *kv = open_kv("kv");
    assert(efs_kv_put(kv, (const uint8_t *)"\0\1row", 5, (const uint8_t *)"v", 1) == EFS_OK);
    assert(efs_kv_lsm_sync_now(kv) == EFS_OK);
    efs_kv_lsm_close(kv);
}

static int has(const char *kvname, const uint8_t *key, uint32_t klen)
{
    struct efs_kv *kv = open_kv(kvname);
    uint8_t v[8];
    uint32_t vl = sizeof(v);
    int rc = efs_kv_get(kv, key, klen, v, &vl);
    efs_kv_lsm_close(kv);
    assert(rc == EFS_OK || rc == EFS_ERR_NOT_FOUND);
    return rc == EFS_OK;
}

static void rebuilt(void)
{
    uint8_t m0[7], m2[7];
    efs_import_mark_key(0, m0);
    efs_import_mark_key(2, m2);
    assert(exists(at("rebuild")) == 0 && exists(at("kv.new")) == 0);
    assert(exists(at("applied.0")) == 0 && exists(at("applied.2")) == 0 && exists(at("identity.bin")) == 1);
    assert(has("kv", m0, 7) && has("kv", m2, 7) && !has("kv", (const uint8_t *)"\0\1row", 5));
    assert(has("kv.damaged", (const uint8_t *)"\0\1row", 5) && !has("kv.damaged", m0, 7));
    assert(efs_kv_rebuild_pending(md) == 0);
}

static int run_cut(int cut)
{
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        char err[512];
        g_cut = cut;
        _exit(efs_kv_rebuild(md, err, sizeof(err)) == EFS_OK ? 0 : 1);
    }
    int st = 0;
    assert(waitpid(child, &st, 0) == child && WIFEXITED(st));
    return WEXITSTATUS(st);
}

int main(int argc, char **argv)
{
    char err[512], name[32];
    assert(argc == 2);

    member(argv[1], "whole");
    assert(efs_kv_rebuild(md, err, sizeof(err)) == EFS_OK);
    rebuilt();

    /* kv, kv.new, kv.damaged, applied.0 after each cut: the table on the design page. */
    static const int left[6][4] = {{0}, {1, 0, 0, 1}, {1, 1, 0, 1}, {1, 1, 0, 0}, {0, 1, 1, 0}, {1, 0, 1, 0}};
    for (int cut = 1; cut <= 5; cut++) {
        snprintf(name, sizeof(name), "cut%d", cut);
        member(argv[1], name);
        assert(run_cut(cut) == 40);
        assert(efs_kv_rebuild_pending(md) == 1);
        assert(exists(at("kv")) == left[cut][0] && exists(at("kv.new")) == left[cut][1] &&
               exists(at("kv.damaged")) == left[cut][2] && exists(at("applied.0")) == left[cut][3]);
        /* cut again at the same place, then let it finish */
        assert(run_cut(cut) == (cut == 1 || cut == 4 ? 0 : 40));
        if (efs_kv_rebuild_pending(md))
            assert(efs_kv_rebuild(md, err, sizeof(err)) == EFS_OK);
        rebuilt();
        printf("cut %d PASS\n", cut);
    }

    /* an earlier rebuild's engine is never overwritten */
    snprintf(md, sizeof(md), "%s/whole", argv[1]);
    assert(efs_kv_rebuild(md, err, sizeof(err)) == EFS_ERR_EXIST && exists(at("rebuild")) == 0);
    rebuilt();

    /* a running server holds owner.lock */
    member(argv[1], "busy");
    int fd = open(at("owner.lock"), O_RDWR | O_CREAT, 0600);
    assert(fd >= 0 && flock(fd, LOCK_EX | LOCK_NB) == 0);
    assert(efs_kv_rebuild(md, err, sizeof(err)) == EFS_ERR_BUSY);
    assert(exists(at("rebuild")) == 0 && exists(at("kv.damaged")) == 0 && exists(at("applied.0")) == 1);
    close(fd);

    /* no engine to set aside, or not a member: nothing is created */
    snprintf(md, sizeof(md), "%s/empty", argv[1]);
    assert(mkdir(md, 0755) == 0);
    assert(efs_kv_rebuild(md, err, sizeof(err)) == EFS_ERR_NOT_FOUND && exists(at("owner.lock")) == 0);
    touch("identity.bin");
    assert(efs_kv_rebuild(md, err, sizeof(err)) == EFS_ERR_NOT_FOUND && exists(at("rebuild")) == 0 &&
           exists(at("kv")) == 0);
    puts("refusals PASS");
    return 0;
}
'''

# The start looks for the marker under the store lock and before it writes the next boot counter.
efsd = (root / 'src/server/efsd.c').read_text()
opened = efsd.index('member_store_open_mode(&server.mstore')
assert opened < efsd.index('efs_kv_rebuild_pending(mdraft)') < efsd.index('member_store_boot(&server.mstore')

with tempfile.TemporaryDirectory(prefix='efs-k548-') as t:
    work = Path(t)
    (work / 'h.c').write_text(HARNESS)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-w', *cflags(), '-I', str(root / 'include'),
                    '-I', str(root / 'src'), '-I', str(root / 'src/common'), str(work / 'h.c'), libefs(),
                    '-lpthread', '-o', str(work / 'h')], check=True, timeout=timeout(120))
    subprocess.run([*wrap(), str(work / 'h'), str(work)], check=True, timeout=timeout(60))


def live():
    store = os.environ.get('EFS_STORE_ROOT')
    binary = root / 'efsd'
    if not store or not binary.is_file() or os.uname().sysname != 'Linux':
        print('K548 live arm NOTRUN: needs Linux, a built efsd and EFS_STORE_ROOT')
        return
    with tempfile.TemporaryDirectory(prefix='efs-k548-live-', dir=store) as d:
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            addr = '127.0.0.1:%d' % s.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
        opts = ['--discovery-port', '0', '--quota', '1G']

        def efsd_run(*args):
            return subprocess.run([str(binary), *args], env=env, capture_output=True, text=True,
                                  timeout=timeout(60))

        r = efsd_run('--init-cluster', addr, d, *opts)
        assert r.returncode == 0, r.stderr
        with open(Path(d) / 'server.log', 'w') as log:
            server = subprocess.Popen([str(binary), addr, d, *opts], env=env, stdout=log, stderr=log)
            try:
                for _ in range(300):
                    if (Path(d) / 'mdraft/kv').is_dir():
                        break
                    assert server.poll() is None, (Path(d) / 'server.log').read_text()
                    time.sleep(0.1)
                r = efsd_run('--rebuild-kv', d)
                assert r.returncode == 1 and 'running efsd' in r.stderr, r.stderr
                assert not (Path(d) / 'mdraft/kv.damaged').exists()
            finally:
                server.send_signal(signal.SIGTERM)
                server.wait(timeout=timeout(60))
        (Path(d) / 'mdraft/rebuild').touch()
        r = efsd_run(addr, d, *opts)
        assert r.returncode == 1 and 'unfinished rebuild' in r.stderr, r.stderr
        r = efsd_run('--rebuild-kv', d)
        assert r.returncode == 0 and (Path(d) / 'mdraft/kv.damaged').is_dir(), r.stderr
        assert not (Path(d) / 'mdraft/rebuild').exists()
        print('K548 live arm PASS: refused beside a running efsd; a start refused on the marker')


live()
print('K548 rebuild PASS')
