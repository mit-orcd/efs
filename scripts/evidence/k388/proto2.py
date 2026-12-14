#!/usr/bin/env python3
# K388 EXPERIMENT, scratch tree only, apply after proto.py: ways to name the file for the probe, and a probe only
# when another mount waits.
#   K388_NAME=scan (proto.py: a name in the root, open+fsync) | virt (".k388.<ino>" answered by the daemon,
#   open+fsync) | xattr (the same name, setxattr "system.efs.k388"; no open).
#   K388_POLL_MS=P: the holder keeps the turn until another mount waits, and looks every P ms. Unset: probe at once.
def patch(path, anchor, new, before=False):
    t = open(path).read()
    assert t.count(anchor) >= 1, anchor
    open(path, 'w').write(t.replace(anchor, new + anchor if before else anchor + new, 1))


w = 'src/client/efs_fuse/write.c'
t = open(w).read()

# the thread probe names the file by K388_NAME
a = t.index('    char path[4096] = "";\n')
b = t.index('    k388_tid(tid, 0);\n    return NULL;', a)
t = t[:a] + '''    char path[4096] = "";
    const char *how = getenv("K388_NAME");
    k388_tid(0, tid);
    if (how && strcmp(how, "scan")) {
        snprintf(path, sizeof(path), "%s/.k388.%llu", k388_mnt(), (unsigned long long)ino);
    } else {
        DIR *d = opendir(k388_mnt());
        for (struct dirent *e; d && (e = readdir(d));)
            if ((efs_ino_t)e->d_ino == ino) {
                snprintf(path, sizeof(path), "%s/%s", k388_mnt(), e->d_name);
                break;
            }
        if (d)
            closedir(d);
    }
    int fd = -1, ok;
    if (how && !strcmp(how, "xattr")) {
        ok = setxattr(path, "system.efs.k388", "", 0, 0) == 0;
    } else {
        fd = path[0] ? open(path, O_RDONLY) : -1;
        ok = fd >= 0 && fsync(fd) == 0;
    }
    if (!ok) {
        k388_note("probe-failed", ino);
        fprintf(stderr, "K388 probe-failed ino=%llu path=%s errno=%d\\n", (unsigned long long)ino, path, errno);
        k388_release(ino);
    }
    if (fd >= 0)
        close(fd);
''' + t[b:]

# the child probe: the same three ways
a = t.index('    char *av[] = { "python3", "-I", "-c",')
b = t.index('    pid_t pid;\n', a)
t = t[:a] + '''    const char *how = getenv("K388_NAME");
    char *av[] = { "python3", "-I", "-c",
        "import os,sys\\n"
        "m,i,h=sys.argv[1],sys.argv[2],sys.argv[3]\\n"
        "if h=='scan': p=m+'/'+[e.name for e in os.scandir(m) if e.inode()==int(i)][0]\\n"
        "else: p=m+'/.k388.'+i\\n"
        "os.setxattr(p,'system.efs.k388',b'') if h=='xattr' else os.fsync(os.open(p,os.O_RDONLY))\\n",
        (char *)k388_mnt(), num, (char *)(how ? how : "scan"), NULL };
''' + t[b:]

# probe on demand: the holder watches for a waiter, a waiter goes before the holder's next call
t = t.replace('#include <sys/file.h>\n', '#include <sys/file.h>\n#include <sys/xattr.h>\n', 1)
t = t.replace('static void k388_take(efs_ino_t ino)\n{\n', r'''static unsigned long long k388_epoch[4096];

static void k388_want(char *p, size_t n, efs_ino_t ino)
{
    snprintf(p, n, "%s/want.%llu", getenv("K388_TURN"), (unsigned long long)ino);
}

struct k388_watch_arg { efs_ino_t ino; int i; unsigned long long epoch; };

static void *k388_watch_main(void *arg)
{
    struct k388_watch_arg w = *(struct k388_watch_arg *)arg;
    free(arg);
    char p[512];
    k388_want(p, sizeof(p), w.ino);
    long us = (long)(atof(getenv("K388_POLL_MS")) * 1000);
    for (;;) {
        pthread_mutex_lock(&k388_mu);
        int live = k388_t[w.i].held && k388_epoch[w.i] == w.epoch;
        pthread_mutex_unlock(&k388_mu);
        if (!live)
            return NULL;
        if (access(p, F_OK) == 0)
            break;
        usleep(us);
    }
    return (getenv("K388_PROBE_PROC") ? k388_proc_main : k388_probe_main)((void *)(uintptr_t)w.ino);
}

static void k388_take(efs_ino_t ino)
{
''', 1)
old = '''    while (flock(fd, LOCK_EX) != 0 && errno == EINTR) /* stand-in: no deadline */
        ;
'''
assert old in t
t = t.replace(old, '''    char want[512];
    k388_want(want, sizeof(want), ino);
    while (access(want, F_OK) == 0) /* another mount waits: it goes first */
        usleep(50);
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
        int wf = open(want, O_CREAT | O_WRONLY | O_CLOEXEC, 0600);
        if (wf >= 0)
            close(wf);
        while (flock(fd, LOCK_EX) != 0 && errno == EINTR) /* stand-in: no deadline */
            ;
        unlink(want);
    }
''', 1)
old = '''    pthread_t th;
    if (pthread_create(&th, NULL, getenv("K388_PROBE_PROC") ? k388_proc_main : k388_probe_main, (void *)(uintptr_t)ino) == 0)
        pthread_detach(th);
    else
        k388_release(ino);
'''
assert old in t
t = t.replace(old, '''    pthread_t th;
    void *(*run)(void *) = getenv("K388_PROBE_PROC") ? k388_proc_main : k388_probe_main;
    void *arg = (void *)(uintptr_t)ino;
    if (getenv("K388_POLL_MS")) {
        struct k388_watch_arg *a2 = malloc(sizeof(*a2));
        pthread_mutex_lock(&k388_mu);
        for (i = 0; k388_t[i].ino != ino; i++)
            ;
        *a2 = (struct k388_watch_arg){ino, i, ++k388_epoch[i]};
        pthread_mutex_unlock(&k388_mu);
        run = k388_watch_main;
        arg = a2;
    }
    if (pthread_create(&th, NULL, run, arg) == 0)
        pthread_detach(th);
    else
        k388_release(ino);
''', 1)
open(w, 'w').write(t)

# the daemon answers the by-inode name, and the xattr probe
patch('src/client/efs_fuse/ll_run.c', 'void ll_lookup(fuse_req_t req, fuse_ino_t parent, const char *name)\n{\n    struct fuse_entry_param e;\n    int rc;\n',
      '''    int k388_is_probe(pid_t tid);
    if (parent == FUSE_ROOT_ID && !strncmp(name, ".k388.", 6) && k388_is_probe(fuse_req_ctx(req)->pid)) {
        struct stat st;
        fuse_ino_t ino = strtoull(name + 6, NULL, 10);
        rc = efs_fuse_getattr_ino(ino, &st, NULL);
        if (rc) {
            fuse_reply_err(req, -rc);
        } else {
            fill_entry(ino, &e, &st);
            fuse_reply_entry(req, &e);
        }
        return;
    }
''')
patch('src/client/efs_fuse/main.c', '                        const char *value, size_t size, int flags)\n{\n',
      '''    if (!strcmp(name, "system.efs.k388")) {
        if (!k388_is_probe(fuse_req_ctx(req)->pid)) {
            fuse_reply_err(req, EOPNOTSUPP); /* nobody but the mount's own helper is answered */
            return;
        }
        fprintf(stderr, "K388 probe-fsync ino=%llu pid=%d\\n", (unsigned long long)ino, (int)fuse_req_ctx(req)->pid);
        k388_note("probe-fsync", (efs_ino_t)ino);
        k388_release((efs_ino_t)ino);
        fuse_reply_err(req, 0);
        return;
    }
''')

# K388 B1: ftruncate() takes the turn too (K388_TRUNC set), given up by the same probe after the call.
t = open(w).read().replace('static void k388_take(efs_ino_t ino)\n{\n', 'void k388_take(efs_ino_t ino)\n{\n', 1)
open(w, 'w').write(t)
patch('src/client/efs_fuse/ll_run.c', '    if (to_set & FUSE_SET_ATTR_SIZE) {\n',
      '        void k388_take(efs_ino_t ino);\n        if (getenv("K388_TRUNC"))\n            k388_take((efs_ino_t)ino);\n')
