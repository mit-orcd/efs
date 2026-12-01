/* K171 step 2 probe: what a FUSE server hears when a process blocked in write()
 * is signalled. A one-file filesystem (/f) whose write() is held for HOLD_MS and
 * whose interrupt callback only logs, and the writer that is signalled.
 *   cc -O1 -Wall -pthread $(pkg-config --cflags fuse3) interrupt_probe.c \
 *      -o interrupt_probe $(pkg-config --libs fuse3)
 *   interrupt_probe fs <mountpoint> <max_threads>
 *   interrupt_probe write <file>
 * Run by interrupt_probe.py. */
#define _GNU_SOURCE
#define FUSE_USE_VERSION 312
#include <errno.h>
#include <fcntl.h>
#include <fuse_lowlevel.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int env_ms(const char *name)
{
    const char *v = getenv(name);
    return v ? atoi(v) : 0;
}

static void status_fields(const char *path, char *out, size_t cap)
{
    FILE *f = fopen(path, "r");
    char line[256];
    size_t n = 0;
    out[0] = 0;
    if (!f) {
        snprintf(out, cap, "unreadable errno=%d", errno);
        return;
    }
    while (fgets(line, sizeof(line), f))
        if (!strncmp(line, "Tgid:", 5) || !strncmp(line, "SigPnd:", 7) ||
            !strncmp(line, "ShdPnd:", 7) || !strncmp(line, "State:", 6)) {
            line[strcspn(line, "\n")] = 0;
            n += (size_t)snprintf(out + n, n < cap ? cap - n : 0, " [%s]", line);
        }
    fclose(f);
}

static void interrupted(fuse_req_t req, void *data)
{
    const char *op = data;
    pid_t pid = fuse_req_ctx(req)->pid;
    char a[512], b[512], p1[64], p2[96];
    snprintf(p1, sizeof(p1), "/proc/%d/status", pid);
    snprintf(p2, sizeof(p2), "/proc/%d/task/%d/status", pid, pid);
    status_fields(p1, a, sizeof(a));
    status_fields(p2, b, sizeof(b));
    fprintf(stderr, "t=%ld interrupt of %s ctx.pid=%d status:%s task:%s\n", now_ms(), op, pid, a, b);
}

static void file_attr(struct stat *st, fuse_ino_t ino)
{
    memset(st, 0, sizeof(*st));
    st->st_ino = ino;
    st->st_mode = ino == 1 ? S_IFDIR | 0755 : S_IFREG | 0666;
    st->st_nlink = 1;
}

static void op_lookup(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    struct fuse_entry_param e = { .ino = 2 };
    if (parent != 1 || strcmp(name, "f")) {
        fuse_reply_err(req, ENOENT);
        return;
    }
    file_attr(&e.attr, 2);
    fuse_reply_entry(req, &e);
}

static void op_getattr(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    struct stat st;
    (void)fi;
    file_attr(&st, ino);
    fuse_reply_attr(req, &st, 0);
}

static void op_open(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    (void)ino;
    fi->direct_io = 1; /* as efs-fuse: one request per write(), no writeback cache */
    fuse_reply_open(req, fi);
}

static void op_write(fuse_req_t req, fuse_ino_t ino, const char *buf, size_t size,
                     off_t off, struct fuse_file_info *fi)
{
    (void)ino; (void)buf; (void)off; (void)fi;
    int pid = fuse_req_ctx(req)->pid;
    fprintf(stderr, "t=%ld write start ctx.pid=%d\n", now_ms(), pid);
    fuse_req_interrupt_func(req, interrupted, "write");
    usleep((useconds_t)env_ms("HOLD_MS") * 1000); /* a probe: the hold is the subject */
    fuse_req_interrupt_func(req, NULL, NULL);
    /* What a second read finds, long after the one interrupt. */
    char status[512], path[64];
    snprintf(path, sizeof(path), "/proc/%d/status", pid);
    status_fields(path, status, sizeof(status));
    fprintf(stderr, "t=%ld write reply ctx.pid=%d status read again:%s\n", now_ms(), pid, status);
    fuse_reply_write(req, size);
}

static void op_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    (void)ino; (void)fi;
    fprintf(stderr, "t=%ld flush start ctx.pid=%d\n", now_ms(), fuse_req_ctx(req)->pid);
    fuse_req_interrupt_func(req, interrupted, "flush"); /* called here if one already arrived */
    usleep((useconds_t)env_ms("FLUSH_MS") * 1000);
    fuse_req_interrupt_func(req, NULL, NULL);
    fprintf(stderr, "t=%ld flush reply ctx.pid=%d\n", now_ms(), fuse_req_ctx(req)->pid);
    fuse_reply_err(req, 0);
}

static int serve(const char *mnt, int max_threads)
{
    static const struct fuse_lowlevel_ops ops = {
        .lookup = op_lookup, .getattr = op_getattr, .open = op_open,
        .write = op_write, .flush = op_flush,
    };
    char *argv[] = { "interrupt_probe", NULL };
    struct fuse_args args = FUSE_ARGS_INIT(1, argv);
    struct fuse_session *se = fuse_session_new(&args, &ops, sizeof(ops), NULL);
    if (!se || fuse_set_signal_handlers(se) || fuse_session_mount(se, mnt))
        return 1;
    struct fuse_loop_config *cfg = fuse_loop_cfg_create();
    fuse_loop_cfg_set_max_threads(cfg, (unsigned)max_threads);
    int rc = fuse_session_loop_mt(se, cfg);
    fuse_loop_cfg_destroy(cfg);
    fuse_session_unmount(se);
    fuse_session_destroy(se);
    return rc ? 1 : 0;
}

static void on_usr1(int sig)
{
    (void)sig;
}

static void *writer(void *arg)
{
    int fd = *(int *)arg;
    char block[4096] = { 0 };
    printf("writer tid %ld\n", (long)syscall(SYS_gettid));
    fflush(stdout);
    ssize_t n = write(fd, block, sizeof(block));
    printf("t=%ld write returned %zd errno=%d\n", now_ms(), n, n < 0 ? errno : 0);
    fflush(stdout);
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "fs"))
        return serve(argv[2], atoi(argv[3]));
    if (argc != 3 || strcmp(argv[1], "write"))
        return 2;
    struct sigaction sa = { .sa_handler = on_usr1 };
    sigaction(SIGUSR1, &sa, NULL);
    int fd = open(argv[2], O_WRONLY);
    if (fd < 0)
        return 1;
    pthread_t t;
    pthread_create(&t, NULL, writer, &fd); /* the write() is not on the main thread */
    pthread_join(t, NULL);
    return close(fd) ? 1 : 0;
}
