#include "efs/delegation.h"
#include "efs/metrics.h"
#include "efs/settings.h"
#include "efs/rdma.h"
#include "../common/parse_host_port.h"
#include "efs/cli_help.h"
#include "efs/common.h"
#include "efs/storage_capacity.h"
#include "efs/log_ts.h"
#include "efs/network.h"
#include "efs/member_view.h"
#include "efs/version.h"
#include "server_internal.h"
#include "storage_port.h"
#include "discovery.h"
#include <arpa/inet.h>
#include "storage_roots.h"
#include "kv_rebuild.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/file.h>
#include <errno.h>
#include <dirent.h>
#include <mntent.h>
#include <limits.h>
#include <pthread.h>
#include <poll.h>
#include <fcntl.h>
#include <signal.h>
#include <execinfo.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include "../common/recorder_stop.h"
#include "../common/recorder_start.h"
#include <sys/resource.h>
#include <sys/syscall.h>
#if defined(__GLIBC__)
#include <malloc.h>
#endif
#include <time.h>
#include "efs/telemetry.h"

struct efsd_server *g_server = NULL;


/* Alternate stack so SIGSEGV from stack overflow can still report. */
static char g_efsd_altstack[256 * 1024];

/* Crash diagnostics are best effort: retry interruption, but a short/error
 * stderr write cannot be recovered here. Preserve the interrupted errno. */
static void efsd_diagnostic_write(const void *data, size_t len)
{
    int saved_errno = errno;
    ssize_t written;
    do { written = write(STDERR_FILENO, data, len); }
    while (written < 0 && errno == EINTR);
    errno = saved_errno;
}

static void efsd_fatal_signal(int sig)
{
    const char *name = "signal";
    if (sig == SIGSEGV)
        name = "SIGSEGV";
    else if (sig == SIGBUS)
        name = "SIGBUS";
    else if (sig == SIGABRT)
        name = "SIGABRT";
    else if (sig == SIGILL)
        name = "SIGILL";
    else if (sig == SIGFPE)
        name = "SIGFPE";
    char buf[160];
    int n = snprintf(buf, sizeof(buf), "efsd: fatal %s (%d)\n", name, sig);
    if (n > 0)
        efsd_diagnostic_write(buf, (size_t)n);
    {
        void *frames[64];
        int nf = backtrace(frames, 64);
        backtrace_symbols_fd(frames, nf, STDERR_FILENO);
    }
    signal(sig, SIG_DFL);
    raise(sig);
}

static void efsd_install_crash_handlers(void)
{
#ifdef __SANITIZE_ADDRESS__
    /* Let ASAN own fatal signals so we get a full report. */
    (void)g_efsd_altstack;
    (void)efsd_fatal_signal;
    return;
#endif
    stack_t ss;
    memset(&ss, 0, sizeof(ss));
    ss.ss_sp = g_efsd_altstack;
    ss.ss_size = sizeof(g_efsd_altstack);
    if (sigaltstack(&ss, NULL) != 0)
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "Warning: sigaltstack failed: %s\n", strerror(errno));

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = efsd_fatal_signal;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = SA_RESETHAND | SA_ONSTACK;
    sigaction(SIGSEGV, &sa, NULL);
    sigaction(SIGBUS, &sa, NULL);
    sigaction(SIGABRT, &sa, NULL);
    sigaction(SIGILL, &sa, NULL);
    sigaction(SIGFPE, &sa, NULL);
}

static void usage(const char *prog)
{
    efs_cli_help(stderr,prog,NULL);
}

static int add_storage_path(struct efsd_server *s, const char *path)
{
    if (!path || !*path)
        return -1;
    if (s->storage_path_count >= EFS_MAX_STORAGE_PATHS) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "Too many --storage paths (max %d)\n", EFS_MAX_STORAGE_PATHS);
        return -1;
    }
    strncpy(s->storage_paths[s->storage_path_count], path,
            sizeof(s->storage_paths[0]) - 1);
    s->storage_paths[s->storage_path_count][sizeof(s->storage_paths[0]) - 1] = '\0';
    s->storage_path_count++;
    return 0;
}

static int parse_storage_arg(struct efsd_server *s, const char *arg)
{
    char buf[EFS_MAX_PATH * EFS_MAX_STORAGE_PATHS];
    strncpy(buf, arg, sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = '\0';
    char *save = NULL;
    for (char *tok = strtok_r(buf, ",", &save); tok; tok = strtok_r(NULL, ",", &save)) {
        while (*tok == ' ' || *tok == '\t')
            tok++;
        if (!*tok)
            continue;
        if (add_storage_path(s, tok) != 0)
            return -1;
    }
    return 0;
}

static int mkdir_p(const char *path)
{
    char tmp[8192];
    strncpy(tmp, path, sizeof(tmp) - 1);
    tmp[sizeof(tmp) - 1] = '\0';

    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            mkdir(tmp, 0755);
            *p = '/';
        }
    }
    return mkdir(tmp, 0755);
}

static pid_t g_perf_pid = -1;

/* --strace: `strace -f -tt -T -o <path> -p <pid>`. ptrace stops every
 * syscall of every thread, so this is for one node and a wall question
 * (where did a REPORT's finish_ms go), never for a bandwidth number.
 * Needs kernel.yama.ptrace_scope=0 (runtime on the test hosts).
 * EFS_STRACE_EXPR narrows it, e.g. "trace=fsync,fdatasync,pwrite64,futex"
 * (passed as -e). */
static pid_t g_strace_pid = -1;

/* SIGINT/SIGTERM makes perf finalize perf.data and strace detach; wait
 * up to ~5 s, then SIGKILL. */
static void stop_recorder(pid_t *pidp)
{
    efs_stop_recorder(pidp);
}

static void stop_perf_recorder(void)
{
    stop_recorder(&g_strace_pid);
    stop_recorder(&g_perf_pid);
}

static int parse_host_port(const char *str, char *host, size_t host_len, uint16_t *port)
{
    return efs_parse_host_port(str, host, host_len, port);
}

/* Live handler threads (accept path). Used to cap concurrent conns. */
static volatile int g_live_conns;
/* K395: how many of them are charged to the member allowance, and the allowance for the members there are. An
 * ordinary connection is one of the others. Atomic; g_member_lock only makes check-and-charge one step. */
static volatile int g_member_conns;
static pthread_mutex_t g_member_lock = PTHREAD_MUTEX_INITIALIZER;
static struct efsd_server *g_member_server;
static unsigned member_peers(void)
{
    static unsigned seen = 1;
    /* node_count is written under s->lock. Never wait for it here (the accept loop calls this): when it is taken, the
     * last count read will do. */
    if (g_member_server && !pthread_mutex_trylock(&g_member_server->lock)) {
        __atomic_store_n(&seen, g_member_server->node_count, __ATOMIC_RELAXED);
        pthread_mutex_unlock(&g_member_server->lock);
    }
    unsigned n = __atomic_load_n(&seen, __ATOMIC_RELAXED);
    if (n > EFS_MAX_NODES)
        n = EFS_MAX_NODES;
    return n > 1 ? n - 1 : 1; /* a store not yet formed still takes one peer's worth */
}
static int ordinary_conns(void)
{
    return __atomic_load_n(&g_live_conns, __ATOMIC_SEQ_CST) - __atomic_load_n(&g_member_conns, __ATOMIC_SEQ_CST);
}
static int member_charge(void)
{
    pthread_mutex_lock(&g_member_lock);
    int ok = __atomic_load_n(&g_member_conns, __ATOMIC_SEQ_CST) < (int)(member_peers() * EFS_MEMBER_CONNS_PER_PEER);
    if (ok)
        __atomic_add_fetch(&g_member_conns, 1, __ATOMIC_SEQ_CST);
    pthread_mutex_unlock(&g_member_lock);
    return ok;
}
static void member_release(void)
{
    __atomic_sub_fetch(&g_member_conns, 1, __ATOMIC_SEQ_CST);
}
/* handler.c: this connection declared the member bit under the ordinary cap. With no room it stays ordinary. */
static void member_declared(void)
{
    if (member_charge())
        efs_tls_conn_member = 1;
}
/* K106: nonzero while the listener cannot take a new connection: the leader of a group that cannot be dialed is
 * reachable only over connections already held, and heartbeats keep the followers from electing another. The value
 * is the cause, and each cause clears on the event that ends it: any accept that succeeds (all causes); the
 * listener's own 250 ms poll timeout finding a descriptor free (descriptors only); a live count under the cap
 * (the cap only); buffers and memory only by an accept, as nothing else shows them freed. */
/* ENFILE counts as memory: dup() makes no new open file description, so a probe cannot tell the system table is free. */
enum { STARVED_NONE, STARVED_FDS, STARVED_MEM, STARVED_CAP };
static volatile int g_accept_starved;
static volatile int g_accept_was_starved; /* set when an accept ends the state; read once by the status reply */
int server_accept_starved(void) { return __atomic_load_n(&g_accept_starved, __ATOMIC_ACQUIRE) != STARVED_NONE; }
/* A status request is itself the accept that clears the flag, so its reply would always say 0: the first reply after the
 * state ended reports it as it was before that accept (one reply per episode; the log lines carry the times). */
int server_accept_starved_report(void)
{
    return server_accept_starved() || __atomic_exchange_n(&g_accept_was_starved, 0, __ATOMIC_ACQ_REL);
}
static uint64_t shutdown_now_ms(void);
/* The cap's changes are printed at most once a second (at the cap each freed place is a cleared and a set), the
 * next line saying how many were not; only the printing is limited, the state is not. Accept loop only. */
static uint64_t g_cap_said_ms;
static unsigned g_cap_unsaid;
static const char *g_cap_why;
static void accept_starved_say(int cause, const char *why, unsigned unsaid)
{
    char held[48] = "";
    if (unsaid)
        snprintf(held, sizeof(held), "; %u changes not printed", unsaid);
    efs_telemetry_log(0, "accept-starved: %s (%s, live_conns=%d%s)\n", cause ? "set" : "cleared", why,
            __sync_add_and_fetch(&g_live_conns, 0), held);
}
static void accept_starved_flush(void)
{
    if (!g_cap_unsaid || shutdown_now_ms() - g_cap_said_ms < 1000)
        return;
    g_cap_said_ms = shutdown_now_ms();
    accept_starved_say(__atomic_load_n(&g_accept_starved, __ATOMIC_ACQUIRE), g_cap_why, g_cap_unsaid - 1);
    g_cap_unsaid = 0;
}
static void accept_starved_set(int cause, const char *why)
{
    int was = __atomic_exchange_n(&g_accept_starved, cause, __ATOMIC_ACQ_REL);
    if (was != STARVED_NONE && cause == STARVED_NONE)
        __atomic_store_n(&g_accept_was_starved, 1, __ATOMIC_RELEASE);
    if (was == cause)
        return;
    if (was != STARVED_CAP && cause != STARVED_CAP) {
        accept_starved_say(cause, why, 0);
        return;
    }
    g_cap_why = why;
    if (g_cap_said_ms && shutdown_now_ms() - g_cap_said_ms < 1000) {
        g_cap_unsaid++;
        return;
    }
    g_cap_said_ms = shutdown_now_ms();
    accept_starved_say(cause, why, g_cap_unsaid);
    g_cap_unsaid = 0;
}
/* Registered before thread creation, removed before close. Shutdown never
 * operates on a stale descriptor that another thread may have reused. */
static pthread_mutex_t g_conn_lock = PTHREAD_MUTEX_INITIALIZER;
#define CONN_SLOTS (EFS_SERVER_MAX_CONNS + EFS_MEMBER_CONNS_MAX)
static int g_conn_fds[CONN_SLOTS]; /* fd + 1; zero means free */

static int conn_register(int fd)
{
    int found = 0;
    pthread_mutex_lock(&g_conn_lock);
    for (unsigned i = 0; i < CONN_SLOTS; i++) {
        if (!g_conn_fds[i]) { g_conn_fds[i] = fd + 1; found = 1; break; }
    }
    pthread_mutex_unlock(&g_conn_lock);
    return found;
}

static void conn_unregister(int fd)
{
    pthread_mutex_lock(&g_conn_lock);
    for (unsigned i = 0; i < CONN_SLOTS; i++) {
        if (g_conn_fds[i] == fd + 1) { g_conn_fds[i] = 0; break; }
    }
    pthread_mutex_unlock(&g_conn_lock);
}

static void conn_wake_readers(void)
{
    pthread_mutex_lock(&g_conn_lock);
    for (unsigned i = 0; i < CONN_SLOTS; i++)
        if (g_conn_fds[i]) (void)shutdown(g_conn_fds[i] - 1, SHUT_RD);
    pthread_mutex_unlock(&g_conn_lock);
}


/* K1/W145 part 4 and R4: the whole stop is bounded, not only the handler
 * drain. stop.sh stops each daemon through scripts/server_processes.py
 * stop-file, which waits 60 s for the process to exit and then gives up
 * without SIGKILL. One deadline, EFS_SHUTDOWN_TOTAL_MS from the moment
 * SIGTERM/SIGINT is received, covers every phase: handlers get at most four fifths of
 * it (server_handlers_begin_stop closes each connection before its next
 * request; a group read or apply wait is bounded at 400 ms; a forwarded
 * command by its RPC timeout, sooner if its target answers no hello,
 * K268), and each later stop phase runs on one teardown thread and gets
 * whatever remains of the total.
 * If a handler or a phase's worker is still live at the deadline, efsd
 * refuses to tear shared state down under it (a use-after-free), names the
 * phase and the worker, writes the exit record and exits without teardown,
 * rc EFS_SHUTDOWN_FORCED_RC. Stores are never deleted or modified on that
 * path: durable state needs no teardown, the Raft log is fsynced before any
 * acknowledgement and replays at start.
 * The exit record, <first root>/log/efsd.exit, states the outcome and
 * whether each durability barrier (PUT sync, reclaim journal, usage flush)
 * completed, so the stop script can tell an orderly exit from a forced
 * one. rc 0 is orderly with every barrier done; rc 4 is a completed
 * teardown whose barrier failed.
 * T2: the perf/strace recorders stop in the first teardown phase, inside
 * the same deadline. After the deadline nothing waits on storage or stdio:
 * the exit record and the stderr lines are written by helper threads, the
 * exiting thread waits at most EFS_SHUTDOWN_REPORT_MS for them and then
 * calls _exit(3) whether or not they finished; a record that could not be
 * written in time reads as "unknown" to the stop script. The report ends at
 * EFS_SHUTDOWN_LIMIT_MS - EFS_SHUTDOWN_EXIT_MARGIN_MS after the stop signal
 * (shutdown_report), so signal to exit is at most EFS_SHUTDOWN_LIMIT_MS = 55 s,
 * inside the stop script's 60 s wait. (A thread in an
 * uninterruptible kernel wait still delays the kernel's process teardown;
 * no user-space bound can cover that.) */
#define EFS_SHUTDOWN_TOTAL_MS 50000u
#define EFS_SHUTDOWN_REPORT_MS 4000u
#define EFS_SHUTDOWN_EXIT_MARGIN_MS 500u
#define EFS_SHUTDOWN_LIMIT_MS 55000u
_Static_assert(EFS_SHUTDOWN_TOTAL_MS + EFS_SHUTDOWN_REPORT_MS + EFS_SHUTDOWN_EXIT_MARGIN_MS <
               EFS_SHUTDOWN_LIMIT_MS, "shutdown budgets plus exit margin must stay below the 55 s bound");
#define EFS_SHUTDOWN_FORCED_RC 3
#define EFS_SHUTDOWN_BARRIER_RC 4
#define EFS_SHUTDOWN_EXIT_RECORD "log/efsd.exit"

static uint64_t shutdown_now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000u + (uint64_t)t.tv_nsec / 1000000u;
}

/* Handlers' share of the total; the rest is the teardown's. */
static unsigned shutdown_drain_share(unsigned total_ms)
{
    return total_ms / 5u * 4u;
}

static unsigned shutdown_total_ms(void)
{
#if EFS_FAULTS
    /* Test-only: shorten the bound so a stuck-worker test runs quickly. */
    const char *v = getenv("EFS_FAULT_SHUTDOWN_TOTAL_MS");
    if (v && *v) {
        unsigned long ms = strtoul(v, NULL, 10);
        if (ms >= 1000 && ms <= EFS_SHUTDOWN_TOTAL_MS) return (unsigned)ms;
    }
#endif
    return EFS_SHUTDOWN_TOTAL_MS;
}

/* Test-only (EFS_FAULTS builds): EFS_FAULT_SHUTDOWN_PARK=<worker> parks
 * that worker forever once the stop begins. Production has no such hook. */
int server_shutdown_fault_park(const char *worker)
{
#if EFS_FAULTS
    const char *v = getenv("EFS_FAULT_SHUTDOWN_PARK");
    if (!v || strcmp(v, worker)) return 0;
    /* sync: test-only fault or debug hook */
    fprintf(stderr, "shutdown: injected park of %s\n", worker);
    for (;;) sleep(60);
#else
    (void)worker;
    return 0;
#endif
}

/* Stop-time messages never go through stdio on the stopping thread: a
 * full stderr pipe, or another thread blocked while holding stderr's
 * lock, would hold the stop past its deadline. Each line goes out on a
 * detached helper thread; one that blocks is abandoned at exit. */
static void *shutdown_say_thread(void *arg)
{
    fputs(arg, stderr);
    fflush(stderr);
    free(arg);
    return NULL;
}

__attribute__((format(printf, 1, 2)))
static void shutdown_say(const char *fmt, ...)
{
    char *line = malloc(512);
    if (!line) return;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, 512, fmt, ap);
    va_end(ap);
    if (efsd_pthread_create_detached(shutdown_say_thread, line) != 0)
        free(line);
}

/* Waits for every handler until DEADLINE (monotonic ms); -1 if any is
 * still live then. */
static int shutdown_drain(uint64_t t0, uint64_t deadline)
{
    uint64_t next_note = t0 + 5000;

    for (;;) {
        int live = __sync_add_and_fetch(&g_live_conns, 0);
        if (live <= 0) return 0;
        uint64_t now = shutdown_now_ms();
        if (now >= deadline) return -1;
        if (now >= next_note) {
            shutdown_say("shutdown: waiting for %d live handlers (%llu of %llu ms)\n", live,
                         (unsigned long long)(now - t0), (unsigned long long)(deadline - t0));
            next_note += 5000;
        }
        usleep(50 * 1000);
    }
}

/* Durability barriers the exit record reports. */
enum { SD_PUT_SYNC, SD_RECLAIM, SD_USAGE, SD_METADATA, SD_NBARRIERS };
enum { SD_NOT_REACHED, SD_DONE, SD_FAILED, SD_STUCK, SD_NOT_APPLICABLE };
static const char *const sd_barrier_names[SD_NBARRIERS] = {
    "put_sync", "reclaim_journal", "usage_flush", "metadata_persist"
};
static const char *const sd_state_names[] = { "not_reached", "done", "failed", "stuck", "not_applicable" };

static int sd_recorders(struct efsd_server *s) { (void)s; stop_perf_recorder(); return 0; }
static int sd_rejoin(struct efsd_server *s) { server_stop_rejoin(s); return 0; }
static int sd_recovery(struct efsd_server *s) { (void)s; server_recovery_stop(); return 0; }
static int sd_packer(struct efsd_server *s) { (void)s; server_packer_stop(); return 0; }
static int sd_writers(struct efsd_server *s) { server_writer_pool_stop(s); return 0; }
static int sd_put_sync(struct efsd_server *s) { return server_put_sync_stop(s); }
static int sd_reclaim(struct efsd_server *s) { server_reclaim_shutdown(s); return 0; }
static int sd_usage(struct efsd_server *s)
{
    server_usage_flush_dirty(s);
    /* A failed save marks the usage dirty again. */
    return __atomic_load_n(&s->usage_dirty, __ATOMIC_ACQUIRE) ? -1 : 0;
}
/* Nothing to replay on the way down: the Raft log is the durability
 * boundary and recovery is WAL replay at next start. */
static int sd_raft(struct efsd_server *s)
{
    server_peer_pool_stop(); /* K223: the threads joined below may be waiting on a member that answers nothing */
    server_stop_heartbeat(s);
    return server_raft_host_stop_checked();
}
static int sd_peers(struct efsd_server *s) { (void)s; server_peer_pool_shutdown(); return 0; }
static int sd_roots(struct efsd_server *s) { server_storage_roots_close(s); return 0; }

static const struct shutdown_phase {
    const char *name;
    const char *worker;   /* what a stuck phase is waiting for */
    int (*run)(struct efsd_server *s);
    int barrier;          /* SD_* index, or -1 */
    int storage_only;
} g_sd_phases[] = {
    { "recorders", "perf/strace recorder processes", sd_recorders, -1, 0 },
    { "rejoin", "rejoin thread", sd_rejoin, -1, 0 },
    { "recovery", "K36 verified recovery thread", sd_recovery, -1, 1 },
    { "packer", "packer thread", sd_packer, -1, 1 },
    { "writer-pool", "writer threads", sd_writers, -1, 1 },
    { "put-sync", "PUT sync committer threads", sd_put_sync, SD_PUT_SYNC, 1 },
    { "reclaim", "reclaim journal, deleter and recovery threads", sd_reclaim, SD_RECLAIM, 1 },
    { "usage-flush", "usage record write", sd_usage, SD_USAGE, 1 },
    { "raft-host", "Raft host threads", sd_raft, SD_METADATA, 0 },
    { "peer-pool", "peer pool connections", sd_peers, -1, 0 },
    { "storage-roots", "storage root close", sd_roots, -1, 1 },
};
#define SD_NPHASES (sizeof(g_sd_phases) / sizeof(g_sd_phases[0]))

static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    struct efsd_server *s;
    unsigned phase;          /* running phase; SD_NPHASES when done */
    int barrier[SD_NBARRIERS];
} g_sd = { .mu = PTHREAD_MUTEX_INITIALIZER };

static void *shutdown_teardown_thread(void *arg)
{
    (void)arg;
    for (unsigned i = 0; i < SD_NPHASES; i++) {
        pthread_mutex_lock(&g_sd.mu);
        if (g_sd.s->member_mode == EFS_MEMBER_MODE_METADATA && g_sd_phases[i].storage_only) {
            if (g_sd_phases[i].barrier >= 0)
                g_sd.barrier[g_sd_phases[i].barrier] = SD_NOT_APPLICABLE;
            pthread_mutex_unlock(&g_sd.mu);
            continue;
        }
        g_sd.phase = i;
        pthread_mutex_unlock(&g_sd.mu);
        int rc = g_sd_phases[i].run(g_sd.s);
        pthread_mutex_lock(&g_sd.mu);
        if (g_sd_phases[i].barrier >= 0)
            g_sd.barrier[g_sd_phases[i].barrier] = rc == 0 ? SD_DONE : SD_FAILED;
        pthread_mutex_unlock(&g_sd.mu);
    }
    pthread_mutex_lock(&g_sd.mu);
    g_sd.phase = SD_NPHASES;
    pthread_cond_broadcast(&g_sd.cv);
    pthread_mutex_unlock(&g_sd.mu);
    return NULL;
}

/* The exit report: one stderr line and the same fields in the exit
 * record. Both are written on detached helper threads; the caller waits
 * at most EFS_SHUTDOWN_REPORT_MS and goes on whether or not they finished,
 * so a stalled storage root or a blocked stderr cannot hold the exit. A
 * record that is not written in time, or not at all, leaves the outcome
 * unknown to the stop script, which then never reports an orderly stop.
 * One report per process. */
static struct {
    char path[8192], tmp[8300];
    char record[1024];
    size_t record_len;
    char line[2048];
    int done;                /* helpers finished */
} g_report;

/* Test-only (EFS_FAULTS builds): EFS_FAULT_SHUTDOWN_RECORD_PARK=write or
 * =fsync parks the exit-record helper forever before that step, as a
 * stalled storage root would. */
static void shutdown_fault_record_park(const char *step)
{
#if EFS_FAULTS
    const char *v = getenv("EFS_FAULT_SHUTDOWN_RECORD_PARK");
    if (v && !strcmp(v, step))
        for (;;) sleep(60);
#else
    (void)step;
#endif
}

static void *shutdown_record_thread(void *arg)
{
    (void)arg;
    int fd = open(g_report.tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    int ok = fd >= 0;
    if (ok) shutdown_fault_record_park("write");
    for (size_t off = 0; ok && off < g_report.record_len;) {
        ssize_t w = write(fd, g_report.record + off, g_report.record_len - off);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) ok = 0; else off += (size_t)w;
    }
    if (ok) shutdown_fault_record_park("fsync");
    if (ok && fsync(fd) != 0) ok = 0;
    if (fd >= 0 && close(fd) != 0) ok = 0;
    if (ok && rename(g_report.tmp, g_report.path) != 0) ok = 0;
    if (!ok) {
        int e = errno;
        (void)unlink(g_report.tmp);
        /* sync: stop-time line from a helper thread (K01); never on a joined thread */
        fprintf(stderr, "shutdown: could not write exit record %s: %s\n", g_report.path,
                strerror(e));
    }
    __atomic_add_fetch(&g_report.done, 1, __ATOMIC_RELEASE);
    return NULL;
}

static void *shutdown_line_thread(void *arg)
{
    (void)arg;
    fputs(g_report.line, stderr);
    fflush(stderr);
    fflush(stdout);
    __atomic_add_fetch(&g_report.done, 1, __ATOMIC_RELEASE);
    return NULL;
}

/* PREFACE, if set, is stderr text written before the outcome line. Returns
 * 0 when both helpers finished within the bound. */
static int shutdown_report(const struct efsd_server *s, const char *preface,
                           const char *outcome, int rc, const char *phase,
                           const char *worker, uint64_t elapsed_ms, unsigned total_ms,
                           const int barrier[SD_NBARRIERS])
{
    char *buf = g_report.record;
    const size_t cap = sizeof(g_report.record);
    int n = snprintf(buf, cap,
                     "efsd-exit 1\npid=%ld\noutcome=%s\nrc=%d\nphase=%s\nworker=%s\n"
                     "elapsed_ms=%llu\ndeadline_ms=%u\n",
                     (long)getpid(), outcome, rc, phase, worker,
                     (unsigned long long)elapsed_ms, total_ms);
    for (int b = 0; b < SD_NBARRIERS && n > 0 && (size_t)n < cap; b++)
        n += snprintf(buf + n, cap - (size_t)n, "%s=%s\n",
                      sd_barrier_names[b], sd_state_names[barrier[b]]);
    if (n > 0 && (size_t)n < cap)
        n += snprintf(buf + n, cap - (size_t)n, "stores=%s\n",
                      rc == EFS_SHUTDOWN_FORCED_RC ? "preserved" : "closed");
    if (n <= 0 || (size_t)n >= cap) {
        shutdown_say("%sshutdown: exit record overflow\n", preface ? preface : "");
        return -1;
    }
    g_report.record_len = (size_t)n;
    snprintf(g_report.line, sizeof(g_report.line),
             "%sshutdown: outcome=%s rc=%d phase=%s worker=\"%s\" elapsed_ms=%llu "
             "deadline_ms=%u put_sync=%s reclaim_journal=%s usage_flush=%s metadata_persist=%s\n",
             preface ? preface : "", outcome, rc, phase, worker,
             (unsigned long long)elapsed_ms, total_ms,
             sd_state_names[barrier[SD_PUT_SYNC]], sd_state_names[barrier[SD_RECLAIM]],
             sd_state_names[barrier[SD_USAGE]], sd_state_names[barrier[SD_METADATA]]);
    snprintf(g_report.path, sizeof(g_report.path), "%s/" EFS_SHUTDOWN_EXIT_RECORD,
             s->member_mode == EFS_MEMBER_MODE_METADATA ? s->mstore.dir : s->storage_path);
    snprintf(g_report.tmp, sizeof(g_report.tmp), "%s.tmp.%ld", g_report.path, (long)getpid());

    int started = 0;
    if (efsd_pthread_create_detached(shutdown_line_thread, NULL) == 0)
        started++;
    if (efsd_pthread_create_detached(shutdown_record_thread, NULL) == 0)
        started++;
    /* One end from the stop signal: the report never runs past LIMIT - MARGIN. */
    const uint64_t left = elapsed_ms + EFS_SHUTDOWN_EXIT_MARGIN_MS < EFS_SHUTDOWN_LIMIT_MS
                              ? EFS_SHUTDOWN_LIMIT_MS - EFS_SHUTDOWN_EXIT_MARGIN_MS - elapsed_ms : 0;
    const uint64_t end = shutdown_now_ms() + (left < EFS_SHUTDOWN_REPORT_MS ? left : EFS_SHUTDOWN_REPORT_MS);
    while (__atomic_load_n(&g_report.done, __ATOMIC_ACQUIRE) < started &&
           shutdown_now_ms() < end)
        usleep(10 * 1000);
    return started == 2 && __atomic_load_n(&g_report.done, __ATOMIC_ACQUIRE) == 2 ? 0 : -1;
}

/* Leave without stdio: ThreadSanitizer's _exit() interceptor runs
 * fflush(NULL) first, which waits on the lock of a stderr stream whose
 * holder is blocked in write(2) on a full pipe, so the bounded exit below
 * hung for good under TSan (K79). exit_group is _exit minus the flush. */
static void shutdown_leave(int rc)
{
#ifdef SYS_exit_group
    syscall(SYS_exit_group, rc);
#endif
    _exit(rc);
}

/* Never returns. After the deadline nothing here waits on storage, stdio
 * locks or fflush beyond the report bound. */
static void shutdown_forced(const struct efsd_server *s, const char *phase,
                            const char *worker, uint64_t elapsed_ms, unsigned total_ms,
                            const int barrier[SD_NBARRIERS])
{
    char preface[512];
    snprintf(preface, sizeof(preface),
             "shutdown: deadline %u ms passed in phase %s with %s still live; "
             "refusing to tear down shared state under it; exiting without teardown, "
             "stores preserved (rc=%d)\n", total_ms, phase, worker, EFS_SHUTDOWN_FORCED_RC);
    (void)shutdown_report(s, preface, "forced", EFS_SHUTDOWN_FORCED_RC, phase, worker,
                          elapsed_ms, total_ms, barrier);
    shutdown_leave(EFS_SHUTDOWN_FORCED_RC);
}

/* Runs the stop; T0 is when the stop signal arrived (monotonic ms).
 * Returns the exit status of an orderly or barrier-failed stop; a forced
 * stop never returns. */
static int shutdown_bounded(struct efsd_server *s, uint64_t t0)
{
    const unsigned total_ms = shutdown_total_ms();
    const uint64_t end = t0 + total_ms;
    __atomic_store_n(&s->running, 0, __ATOMIC_RELEASE); /* workers exit before their join */
    int none[SD_NBARRIERS] = { SD_NOT_REACHED, SD_NOT_REACHED, SD_NOT_REACHED };

    /* Busy handlers close before their next request; idle pooled readers
     * have no receive timeout, so wake them. Shared state stays until every
     * handler and its TLS cleanup has completed. */
    server_handlers_begin_stop();
    conn_wake_readers();
    if (shutdown_drain(t0, t0 + shutdown_drain_share(total_ms)) != 0) {
        char worker[64];
        snprintf(worker, sizeof(worker), "%d connection handlers",
                 __sync_add_and_fetch(&g_live_conns, 0));
        shutdown_forced(s, "handler-drain", worker, shutdown_now_ms() - t0, total_ms, none);
    }

    pthread_condattr_t ca;
    pthread_condattr_init(&ca);
    pthread_condattr_setclock(&ca, CLOCK_MONOTONIC);
    pthread_cond_init(&g_sd.cv, &ca);
    pthread_condattr_destroy(&ca);
    g_sd.s = s;
    g_sd.phase = 0;
    for (int b = 0; b < SD_NBARRIERS; b++) g_sd.barrier[b] = SD_NOT_REACHED;
    pthread_t tid;
    if (efsd_pthread_create(&tid, shutdown_teardown_thread, NULL) != 0)
        shutdown_forced(s, "teardown-start", "teardown thread (create failed)",
                        shutdown_now_ms() - t0, total_ms, none);

    struct timespec due = { .tv_sec = (time_t)(end / 1000u),
                            .tv_nsec = (long)(end % 1000u) * 1000000L };
    pthread_mutex_lock(&g_sd.mu);
    while (g_sd.phase < SD_NPHASES) {
        int rc = pthread_cond_timedwait(&g_sd.cv, &g_sd.mu, &due);
        if (rc == ETIMEDOUT && g_sd.phase < SD_NPHASES) {
            const struct shutdown_phase *p = &g_sd_phases[g_sd.phase];
            int barrier[SD_NBARRIERS];
            memcpy(barrier, g_sd.barrier, sizeof(barrier));
            if (p->barrier >= 0) barrier[p->barrier] = SD_STUCK;
            /* The teardown thread may be inside shared state: never unlock
             * into it, never join it. */
            shutdown_forced(s, p->name, p->worker, shutdown_now_ms() - t0, total_ms, barrier);
        }
    }
    int barrier[SD_NBARRIERS];
    memcpy(barrier, g_sd.barrier, sizeof(barrier));
    pthread_mutex_unlock(&g_sd.mu);
    pthread_join(tid, NULL);

    int rc = 0;
    for (int b = 0; b < SD_NBARRIERS; b++)
        if (barrier[b] != SD_DONE && barrier[b] != SD_NOT_APPLICABLE)
            rc = EFS_SHUTDOWN_BARRIER_RC;
    /* A report still blocked would hold exit()'s stdio flush: leave
     * without it, like the forced path. */
    if (shutdown_report(s, NULL, rc ? "barrier-failed" : "orderly", rc, "done", "none",
                        shutdown_now_ms() - t0, total_ms, barrier) != 0)
        shutdown_leave(rc);
    return rc;
}

/* ARG is the descriptor times two, plus one when the accept loop already charged the member allowance. */
static void *conn_thread(void *arg)
{
    int fd = (intptr_t)arg >> 1;
    efs_tls_conn_member = (intptr_t)arg & 1;
    /* No SO_RCVTIMEO: a 60s idle timeout FINed pooled client fds and left
     * the FUSE pool in CLOSE-WAIT, so later PUTs never reached the cluster.
     * Wait forever for the next request; keepalive reaps a dead peer. */
    efs_set_recv_timeout(fd, 0);
    efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
    efs_tcp_keepalive(fd);
    struct efs_conn *conn = efs_conn_wrap_tcp(fd, 1);
    if (!conn) {
        conn_unregister(fd);
        close(fd);
        if (efs_tls_conn_member)
            member_release();
        __sync_fetch_and_sub(&g_live_conns, 1);
        return NULL;
    }
    server_handle_conn(conn);
    server_shutdown_fault_park("conn");
    conn_unregister(fd);
    efs_conn_destroy(conn); /* QP (if upgraded) + fd */
    server_handler_tls_cleanup();
    if (efs_tls_conn_member)
        member_release();
    __sync_fetch_and_sub(&g_live_conns, 1);
    return NULL;
}

/* Registers FD and starts its handler; MEMBER: the allowance is already charged. Closes FD on failure. */
static void conn_start(int fd, int member)
{
    __sync_add_and_fetch(&g_live_conns, 1);
    if (conn_register(fd)) {
        if (efsd_pthread_create_detached(conn_thread, (void *)(((intptr_t)fd << 1) | member)) == 0)
            return;
        conn_unregister(fd);
    }
    if (member)
        member_release();
    __sync_fetch_and_sub(&g_live_conns, 1);
    close(fd);
}

/* K395: over the ordinary cap a connection waits here, without a thread, for its declaration: with the member bit and
 * room in the allowance it is served, else closed. Only the accept loop touches this. */
/* len, type, then the declaration. */
#define DECL_FRAME_BYTES (5 + (int)sizeof(struct efs_msg_client_hello))
/* How long a waiting connection may take to send its declaration. Set from the arrival times that the admission line
 * prints, measured between hosts under load. */
#define MEMBER_WAIT_MS 50u
static struct { int fd; uint64_t since_ms; } g_wait[EFS_MEMBER_WAIT_MAX];
static unsigned g_nwait;

static void wait_drop(unsigned i)
{
    g_wait[i] = g_wait[--g_nwait];
}

static int wait_add(int fd)
{
    int lowat = DECL_FRAME_BYTES; /* poll() reports the socket only when the whole declaration is in */
    if (g_nwait >= member_peers() * EFS_MEMBER_WAIT_PER_PEER)
        return 0;
    (void)setsockopt(fd, SOL_SOCKET, SO_RCVLOWAT, &lowat, sizeof(lowat));
    g_wait[g_nwait].fd = fd;
    g_wait[g_nwait++].since_ms = shutdown_now_ms();
    return 1;
}

/* Waiting place I has bytes, or has ended: serve it or close it. The declaration is only peeked at; the handler
 * receives and answers it. */
static void wait_ready(unsigned i)
{
    int fd = g_wait[i].fd, lowat = 1;
    uint8_t frame[DECL_FRAME_BYTES];
    uint32_t len;
    struct efs_msg_client_hello h;
    uint64_t took = shutdown_now_ms() - g_wait[i].since_ms;
    ssize_t n = recv(fd, frame, sizeof(frame), MSG_PEEK | MSG_DONTWAIT);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return;
    wait_drop(i);
    if (n == DECL_FRAME_BYTES) {
        memcpy(&len, frame, sizeof(len));
        memcpy(&h, frame + 5, sizeof(h));
        if (ntohl(len) == 1 + sizeof(h) && frame[4] == EFS_MSG_CLIENT_HELLO &&
            efs_client_hello_check(&h, sizeof(h)) == EFS_OK && (h.features & EFS_HELLO_F_SERVER) &&
            member_charge()) {
            efs_telemetry_log(0, "member-pool: admitted over the cap, declaration after %llu ms\n",
                              (unsigned long long)took);
            (void)setsockopt(fd, SOL_SOCKET, SO_RCVLOWAT, &lowat, sizeof(lowat));
            conn_start(fd, 1);
            return;
        }
    }
    close(fd);
    accept_starved_set(STARVED_CAP, "connection cap");
}

/* Closes the places whose time is up; returns how long poll() may wait. */
static int wait_expire(void)
{
    uint64_t now = shutdown_now_ms();
    int next = 250;
    for (unsigned i = g_nwait; i-- > 0;) {
        uint64_t due = g_wait[i].since_ms + MEMBER_WAIT_MS;
        if (now >= due) {
            /* A declaration already here counts, however late the accept loop is to look. */
            uint8_t frame[DECL_FRAME_BYTES];
            if (recv(g_wait[i].fd, frame, sizeof(frame), MSG_PEEK | MSG_DONTWAIT) == DECL_FRAME_BYTES) {
                wait_ready(i);
                continue;
            }
            close(g_wait[i].fd);
            wait_drop(i);
            accept_starved_set(STARVED_CAP, "connection cap");
        } else if (due - now < (uint64_t)next) {
            next = (int)(due - now);
        }
    }
    return next;
}

/* When the first SIGTERM/SIGINT arrived (monotonic ms); 0 before. The
 * shutdown deadline counts from here. */
static uint64_t g_stop_signal_ms;

int server_stop_requested(void)
{
    return __atomic_load_n(&g_stop_signal_ms, __ATOMIC_ACQUIRE) != 0 ||
           server_handlers_stopping();
}

static void sigint_handler(int sig)
{
    (void)sig;
    uint64_t unset = 0;
    /* clock_gettime is async-signal-safe. */
    __atomic_compare_exchange_n(&g_stop_signal_ms, &unset, shutdown_now_ms(), 0,
                                __ATOMIC_SEQ_CST, __ATOMIC_RELAXED);
    /* Async-signal-safe only: flip the flag. Do not close(listen_fd) here —
     * racing accept()/other threads on a closed fd has segfaulted on Engaging.
     * Without SA_RESTART, accept() returns EINTR and the loop exits. */
    if (g_server)
        __atomic_store_n(&g_server->running, 0, __ATOMIC_SEQ_CST);
}

/* A signal may run on another thread between publishing running and
 * checking the stop flag. Publish first so a stop cannot be overwritten. */
static int startup_begin_running(struct efsd_server *s)
{
    __atomic_store_n(&s->running, 1, __ATOMIC_SEQ_CST);
    if (!__atomic_load_n(&g_stop_signal_ms, __ATOMIC_SEQ_CST))
        return 1;
    __atomic_store_n(&s->running, 0, __ATOMIC_SEQ_CST);
    return 0;
}

/* K33 discovery answer (discovery.h): this node's service endpoint and
 * what it knows of its cluster. Silent while the host is not running. */
static int discovery_info(struct efs_disc_answer *a)
{
    int formed = 0;
    if (!g_server || server_member_view(&a->cluster, &a->count, &formed) != 0)
        return -1;
    a->formed = (uint8_t)formed;
    snprintf(a->addr, sizeof(a->addr), "%s", g_server->addr);
    a->port = g_server->port;
    snprintf(a->build_id, sizeof(a->build_id), "%s", EFS_BUILD_ID);
    return 0;
}

/* Sleep up to ms, returning early when a stop signal arrived. */
static void join_pause(struct efsd_server *s, int ms)
{
    for (int t = 0; t < ms && __atomic_load_n(&s->running, __ATOMIC_ACQUIRE); t += 100)
        poll(NULL, 0, 100);
}

/* K33: find a cluster on the local subnet. The answers of the one cluster
 * found (formed members first), 0 when nobody answered (said, and the
 * caller waits), or -1 when the operator must name a seed (several
 * clusters, no interface, discovery off). */
static int join_discover(struct efsd_server *s, struct efs_disc_answer *out, int max,
                         uint64_t *noted_ms)
{
    struct efs_disc_target t[EFS_DISC_MAX_TARGETS];
    struct efs_disc_answer a[64];
    char names[1024];
    uint64_t clusters[64];
    int nc = 0, n, k = 0;

    if (!s->discovery_port) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "join: no seed given and discovery is off (--discovery-port 0); name "
                "a member: efsd --join ADDR:PORT STORAGE\n");
        return -1;
    }
    int nt = efs_disc_targets(s->discover_on[0] ? s->discover_on : NULL, t,
                              EFS_DISC_MAX_TARGETS, names, sizeof(names));
    if (!nt) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "join: no IPv4 interface that is up%s%s to discover a cluster on; name "
                "a member: efsd --join ADDR:PORT STORAGE\n",
                s->discover_on[0] ? " matches --discover-on " : "", s->discover_on);
        return -1;
    }
    n = efs_disc_probe(t, nt, s->discovery_port, 1500, a, 64);
    if (n < 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "join: cannot send a discovery probe on %s: %s\n", names, strerror(errno));
        n = 0;
    }
    for (int i = 0; i < n; i++) {
        if (strncmp(a[i].build_id, EFS_BUILD_ID, sizeof(a[i].build_id))) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "discovery: %s:%u (cluster %016llx) runs build '%s', this node "
                    "'%s'; ignored\n", a[i].addr, a[i].port, (unsigned long long)a[i].cluster,
                    a[i].build_id, EFS_BUILD_ID);
            continue;
        }
        int j;
        for (j = 0; j < nc && clusters[j] != a[i].cluster; j++)
            ;
        if (j == nc && nc < 64)
            clusters[nc++] = a[i].cluster;
        a[k++] = a[i];
    }
    if (nc > 1) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "discovery: %d clusters answer on %s (UDP port %u):\n", nc, names,
                s->discovery_port);
        for (int j = 0; j < nc; j++)
            for (int i = 0; i < k; i++)
                if (a[i].cluster == clusters[j])
                    /* sync: startup, before the reporter exists */
                    fprintf(stderr, "  cluster %016llx: %s:%u (%s, %u members)\n",
                            (unsigned long long)a[i].cluster, a[i].addr, a[i].port,
                            a[i].formed ? "formed" : "forming", a[i].count);
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "join: several clusters answer; start again naming a member of the one "
                "to join: efsd --join ADDR:PORT STORAGE\n");
        return -1;
    }
    if (!nc) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        uint64_t now = (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
        if (!*noted_ms || now - *noted_ms >= 30000) {
            *noted_ms = now;
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "discovery: no EFS cluster answered on %s (UDP port %u); waiting "
                    "and asking again every 5 s. Start the first node with efsd ADDR:PORT "
                    "STORAGE, or name a member on another subnet: efsd --join ADDR:PORT "
                    "STORAGE\n", names, s->discovery_port);
        }
        return 0;
    }
    int m = 0;
    for (int pass = 1; pass >= 0; pass--)
        for (int i = 0; i < k && m < max; i++)
            if (a[i].formed == pass)
                out[m++] = a[i];
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "discovery: found cluster %016llx (%s, %u members) at %d endpoint%s, "
            "first %s:%u\n", (unsigned long long)out[0].cluster,
            out[0].formed ? "formed" : "forming", out[0].count, m, m == 1 ? "" : "s",
            out[0].addr, out[0].port);
    return m;
}

static int g_join_member_down; /* --join-with-member-down */

/* K498: before a new store says HELLO, every member the cluster lists answers, unless --join-with-member-down: a
 * member that does not answer cannot be replaced or removed, and the newcomer does not take its place. A listed member
 * may simply not be serving yet (a parallel first start), so the caller waits. 0 they all answer (or the cluster is
 * still forming, or this store is listed: it was let in already), 1 some do not (named in who), 2 a member is recorded
 * at this command's own endpoint (named in who: this store is not that member's, so it can never join here), -1 the
 * contact did not answer. Asked only until the first HELLO: a joiner that waited after it would wait for joiners waiting for it.
 * Answering is the reply to the
 * declaration, within the connect bound (EFS_CONNECT_TIMEOUT_SEC, 2 s, per member): a dead host or process and a
 * frozen one are seen, a member whose drive hangs while it still replies is not. */
static int join_members_silent(struct efsd_server *s, const char *host, uint16_t port, char *who, size_t len_who,
                               uint64_t *cluster)
{
    struct efs_conn *c = server_peer_conn_new(host, port);
    who[0] = '\0';
    if (!c)
        return -1;
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    struct efs_membership *m = calloc(1, sizeof(*m));
    int sent = m && !efs_conn_send_msg(c, EFS_MSG_MEMBERSHIP_READ, NULL, 0) &&
               !efs_conn_recv_msg(c, &type, &payload, &len) && type == EFS_MSG_MEMBERSHIP_READ_REPLY;
    int rc = sent ? efs_member_view_parse_reply(payload, len, m) : EFS_ERR_NET;
    free(payload);
    efs_conn_destroy(c);
    size_t used = 0;
    for (uint32_t i = 0; rc == EFS_OK && i < m->count; i++)
        if (m->m[i].token == s->mstore.token) {
            free(m);
            return 0;
        }
    for (uint32_t i = 0; rc == EFS_OK && i < m->count; i++)
        if (m->m[i].port == s->port && !strcmp(m->m[i].addr, s->addr)) {
            *cluster = m->cluster;
            snprintf(who, len_who, "member %u", m->m[i].id);
            free(m);
            return 2;
        }
    for (uint32_t i = 0; rc == EFS_OK && i < m->count; i++) {
        const struct efs_member *p = &m->m[i];
        struct efs_conn *pc = server_peer_conn_new(p->addr, p->port);
        if (pc) {
            efs_conn_destroy(pc);
            continue;
        }
        *cluster = m->cluster;
        if (used < len_who)
            used += (size_t)snprintf(who + used, len_who - used, "%smember %u at %s:%u", used ? ", " : "",
                                     p->id, p->addr, p->port);
    }
    int out = used ? 1 : rc == EFS_OK || rc == EFS_ERR_UNFORMED ? 0 : -1;
    free(m);
    return out;
}

/* K33 (M4', M5): a joining store has no node id. Find a peer (the seed,
 * or one found by discovery), choose this node's endpoint (--listen, or
 * the address of the interface that reaches the peer with the peer's
 * service port) and bind it, then say HELLO every second until the
 * cluster gives this store a node id: a promise for the seed's formation
 * proposal, or the committed revision of its addition (both persisted).
 * 0 (admitted; s->rejoin_addr names the peer), 1 (refused or nothing to
 * join: exit 1) or 2 (stopped by a signal). */
static int join_as_new(struct efsd_server *s, const char *seed_host, uint16_t seed_port,
                       int have_endpoint)
{
    struct efs_disc_answer found[32];
    struct efs_join_note note;
    struct { char addr[64]; uint16_t port; } alt[EFS_MAX_NODES];
    int nfound = 0, next = 0, nalt = 0, cur = -1;
    uint64_t noted_ms = 0;
    time_t last_note = 0;
    char waiting[1024] = ""; /* the members a waiting join last named */
    int asked = 0;           /* every listed member answered once: HELLO may go */
    if (!startup_begin_running(s))
        return 2; /* operator cancelled the join */
    while (__atomic_load_n(&s->running, __ATOMIC_ACQUIRE)) {
        char host[64];
        uint16_t port;
        if (cur >= 0) {
            /* Another member an earlier answer named (the contact went away). */
            snprintf(host, sizeof(host), "%s", alt[cur].addr);
            port = alt[cur].port;
        } else if (seed_host) {
            snprintf(host, sizeof(host), "%s", seed_host);
            port = seed_port;
        } else {
            if (next >= nfound) {
                nfound = join_discover(s, found, 32, &noted_ms);
                next = 0;
                if (nfound < 0)
                    return 1;
                if (!nfound) {
                    join_pause(s, 5000);
                    continue;
                }
            }
            snprintf(host, sizeof(host), "%s", found[next].addr);
            port = found[next].port;
            next++;
        }
        if (s->listen_fd < 0) {
            if (!have_endpoint) {
                if (efs_disc_local_addr(host, port, s->addr, sizeof(s->addr)) != 0) {
                    /* sync: startup, before the reporter exists */
                    fprintf(stderr, "join: no route to %s:%u; retrying\n", host, port);
                    join_pause(s, 1000);
                    continue;
                }
                s->port = port;
            }
            s->listen_fd = efs_listen_tcp(s->addr, s->port, EFS_LISTEN_BACKLOG);
            if (s->listen_fd < 0) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "Failed to listen on %s:%u: %s%s\n", s->addr, s->port,
                        strerror(errno), have_endpoint ? "" :
                        " (this node takes the address that reaches the cluster and its "
                        "service port; give another with --listen ADDR:PORT)");
                return 1;
            }
            if (have_endpoint)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "join: this node's endpoint is %s:%u (--listen)\n", s->addr,
                        s->port);
            else
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "join: this node's endpoint is %s:%u (the interface that "
                        "reaches %s, the cluster's service port)\n", s->addr, s->port, host);
        }
        char silent[1024];
        uint64_t cluster = 0;
        int seen = g_join_member_down || asked ? 0 :
                   join_members_silent(s, host, port, silent, sizeof(silent), &cluster);
        if (!seen)
            asked = 1;
        if (seen == 2) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "join refused: %s of cluster %016llx is recorded at this address (%s:%u) and its store is "
                    "not here. This empty store cannot join at this address, with or without --join-with-member-down. "
                    "Check that the member's drives are mounted; if its store is lost, see the operations guide, 'A "
                    "member whose store is lost'. No request to join was sent.\n", silent, (unsigned long long)cluster,
                    s->addr, s->port);
            return 1;
        }
        if (seen == 1) {
            if (strcmp(silent, waiting)) { /* said when the set changes */
                snprintf(waiting, sizeof(waiting), "%s", silent);
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "join waits: listed and not answering in cluster %016llx: %s. Wait if it is "
                        "starting. Joining a new server does not take its place: this version rebuilds nothing onto it "
                        "and cannot remove the lost member, and on three members the new one adds to those whose loss "
                        "stops the cluster. See the operations guide, 'A member whose store is lost'. To join all the "
                        "same, stop this and repeat the command with --join-with-member-down. No request to join was "
                        "sent (each pass only asks the members whether they answer).\n", (unsigned long long)cluster, silent);
            }
            join_pause(s, 1000);
            continue;
        }
        if (seen == 0 && waiting[0]) {
            waiting[0] = '\0';
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "join: all listed members answer, joining\n");
        }
        memset(&note, 0, sizeof(note));
        int rc = seen < 0 ? -1 : server_join_as_new(s, host, port, &note);
        if (note.npeers) {
            nalt = (int)note.npeers;
            for (int i = 0; i < nalt; i++) {
                snprintf(alt[i].addr, sizeof(alt[i].addr), "%s", note.peer[i].addr);
                alt[i].port = note.peer[i].port;
            }
            if (cur >= nalt)
                cur = -1;
        }
        if (rc == EFS_JOIN_ADMITTED) {
            snprintf(s->rejoin_addr, sizeof(s->rejoin_addr), "%s", host);
            s->rejoin_port = port;
            return 0;
        }
        if (rc == EFS_JOIN_REFUSED_FORMED)
            return 1;
        time_t now = time(NULL);
        if (now - last_note >= 10) {
            last_note = now;
            if (rc == EFS_JOIN_PENDING && note.formed)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "join: pending at %s:%u: cluster %016llx has %u members; this "
                        "store (%016llx) at %s:%u is being added; retrying every second\n",
                        host, port, (unsigned long long)note.cluster, note.count,
                        (unsigned long long)s->mstore.token, s->addr, s->port);
            else if (rc == EFS_JOIN_PENDING)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "join: waiting at %s:%u: cluster %016llx is forming (%u "
                        "joined; formation needs %u); retrying every second\n", host, port,
                        (unsigned long long)note.cluster, note.count, EFS_FORMATION_MIN);
            else
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "join: %s:%u does not answer; retrying\n", host, port);
        }
        if (rc != EFS_JOIN_PENDING && nalt) {
            /* Unreachable: ask the next member it named, then the seed (or
             * the endpoints discovery found) again. */
            cur = cur + 1 < nalt ? cur + 1 : -1;
            join_pause(s, 200);
            continue;
        }
        if (rc != EFS_JOIN_PENDING && !seed_host)
            continue; /* the next endpoint found, or discover again */
        join_pause(s, 1000);
    }
    return waiting[0] ? 1 : 2; /* stopped while waiting for a member: not a join, so not exit 0 */
}

/* F1 RSS plateau (docs/status/2026-10/f1-followups-20261025.md): efsd's live heap
 * is flat under a fixed working set, yet its RSS crept upward for the
 * whole 30-minute D4 load. glibc gave each of efsd's 60-80 threads an
 * arena (59-73 per daemon), and freed memory stayed resident in them:
 * malloc_info showed 27-70 MiB free of 44-93 MiB of arena memory, and
 * the arena count and each arena's high-water mark kept rising with
 * thread turnover and fragmentation. Three bounds, set before any thread
 * exists: at most EFSD_MALLOC_ARENAS arenas; a fixed mmap threshold, so a
 * transient buffer of EFSD_MALLOC_MMAP_BYTES or more is its own mapping and
 * goes back to the kernel on free (glibc's dynamic threshold rose to the
 * largest freed block, up to 32 MiB, after which every block request and
 * payload buffer came from the arenas and fragmented them: with the cap
 * and trim alone the arenas still held 13-41 MiB free after 10 minutes,
 * with the fixed threshold 5-11 MiB); and every EFSD_MALLOC_TRIM_MS the
 * heartbeat thread returns the arenas' free pages (malloc_trim walks every
 * arena). Internal: not knobs. */
#define EFSD_MALLOC_ARENAS 8
#define EFSD_MALLOC_MMAP_BYTES (256 * 1024)
static void efsd_malloc_setup(void)
{
#if defined(__GLIBC__) && defined(M_ARENA_MAX)
    if (mallopt(M_ARENA_MAX, EFSD_MALLOC_ARENAS) != 1)
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "malloc: M_ARENA_MAX %d not applied\n", EFSD_MALLOC_ARENAS);
#endif
#if defined(__GLIBC__) && defined(M_MMAP_THRESHOLD)
    if (mallopt(M_MMAP_THRESHOLD, EFSD_MALLOC_MMAP_BYTES) != 1)
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "malloc: M_MMAP_THRESHOLD %d not applied\n", EFSD_MALLOC_MMAP_BYTES);
#endif
}

void efsd_malloc_trim(void)
{
#if defined(__GLIBC__)
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    malloc_trim(0);
    clock_gettime(CLOCK_MONOTONIC, &b);
    long long us = (b.tv_sec - a.tv_sec) * 1000000ll + (b.tv_nsec - a.tv_nsec) / 1000;
    if (us > 100000)
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "malloc: trim took %lld ms\n", us / 1000);
#endif
}

/* 1 there, 0 not there. Any other failure says so and returns -1: a failed read is never "absent" (K498, K507). */
static int k498_there(const char *dir, const char *name)
{
    char path[EFS_MAX_PATH + 32];
    struct stat st;
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    if (!stat(path, &st))
        return 1;
    if (errno == ENOENT || errno == ENOTDIR)
        return 0;
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "%s: %s\n", path, strerror(errno));
    return -1;
}

/* path made absolute, with the symlinks of the part that exists resolved; its tail need not exist. */
static int absolute_root(const char *path, char out[2 * PATH_MAX])
{
    char abs[2 * PATH_MAX], head[2 * PATH_MAX], real[PATH_MAX];
    if (path[0] == '/')
        snprintf(abs, sizeof(abs), "%s", path);
    else {
        if (!getcwd(head, PATH_MAX))
            return -1;
        snprintf(abs, sizeof(abs), "%s/%s", head, path);
    }
    for (char *p; (p = strstr(abs, "/./"));)
        memmove(p, p + 2, strlen(p + 2) + 1);
    for (size_t n = strlen(abs); n > 1 && abs[n - 1] == '/';)
        abs[--n] = '\0';
    size_t cut = strlen(abs);
    for (;;) {
        snprintf(head, sizeof(head), "%.*s", cut ? (int)cut : 1, abs); /* cut 0: ask about "/" */
        if (realpath(head, real)) {
            snprintf(out, 2 * PATH_MAX, "%s%s", strcmp(real, "/") || !abs[cut] ? real : "", abs + cut);
            return 0;
        }
        if (errno != ENOENT && errno != ENOTDIR)
            return -1;
        while (cut && abs[--cut] != '/')
            ;
    }
}

/* K498 (e), K495's check: a root that is a plain directory while the system has mount points beside it, or beside a
 * directory above it, is probably on a drive that is not mounted (/data1/01/NAME with /data1/02 mounted). Walk up
 * to the nearest mount point. Only file systems on a block device or the network count, and nothing directly under /
 * (every system has mount points there). 1 so, 0 not, -1 the mount table cannot be read. path is cut short. */
static int under_missing_drive(char *path)
{
    const char *table = "/proc/self/mounts";
#if EFS_FAULTS
    const char *fake = getenv("EFS_FAULT_MOUNTS_FILE"); /* test only: a unit cannot mount */
    if (fake && *fake)
        table = fake;
#endif
    for (char *slash; (slash = strrchr(path, '/')) && slash[1];) {
        FILE *f = setmntent(table, "r");
        if (!f)
            return -1;
        size_t parent = (size_t)(slash - path) + 1;
        int self = 0, beside = 0;
        struct mntent *m;
        while ((m = getmntent(f))) {
            if (!strcmp(m->mnt_dir, path))
                self = 1;
            else if ((m->mnt_fsname[0] == '/' || strchr(m->mnt_fsname, ':') || !strcmp(m->mnt_type, "zfs") ||
                      !strcmp(m->mnt_type, "gpfs")) &&
                     !strncmp(m->mnt_dir, path, parent) && m->mnt_dir[parent] && !strchr(m->mnt_dir + parent, '/'))
                beside = 1;
        }
        endmntent(f);
        if (self || slash == path)
            return 0;
        if (beside)
            return 1;
        *slash = '\0';
    }
    return 0;
}

/* K498 (d): everything in dir but lost+found, for the refusal; 0 when there is nothing (or no dir), -1 with errno
 * when it cannot be read. */
static int dir_entries(const char *dir, char *names, size_t len)
{
    DIR *d = opendir(dir);
    names[0] = '\0';
    if (!d)
        return errno == ENOENT ? 0 : -1;
    int n = 0;
    size_t used = 0;
    struct dirent *e;
    while ((errno = 0, e = readdir(d))) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..") || !strcmp(e->d_name, "lost+found"))
            continue;
        if (used < len)
            used += (size_t)snprintf(names + used, len - used, "%s%s", n ? ", " : "", e->d_name);
        n++;
    }
    int bad = errno;
    closedir(d);
    errno = bad;
    return bad ? -1 : n;
}

/* A founding or join that stopped between boot.bin and identity.bin: the meta root holds mdraft only, with a boot.bin
 * at 0 (and the lock). member_store_open() then initializes again. */
static int cut_short(const char *meta_root, const char *names)
{
    char md[EFS_MAX_PATH + 16], in[1024], err[256];
    snprintf(md, sizeof(md), "%s/mdraft", meta_root);
    if (strcmp(names, "mdraft") || dir_entries(md, in, sizeof(in)) < 1 ||
        member_store_lost_identity(md, err, sizeof(err)) != EFS_OK)
        return 0;
    char *save = NULL;
    int boot = 0;
    for (char *n = strtok_r(in, ", ", &save); n; n = strtok_r(NULL, ", ", &save)) {
        if (!strcmp(n, "boot.bin"))
            boot = 1;
        else if (strcmp(n, "owner.lock"))
            return 0;
    }
    return boot;
}

/* One member's RAFT_STATUS, 0 when it cannot be read. */
static int rebuild_ask(const struct efs_member *m, struct efs_msg_raft_status_reply *out)
{
    int fd = efs_connect_tcp(m->addr, m->port);
    if (fd < 0)
        return 0;
    efs_set_recv_timeout(fd, 2000);
    efs_set_send_timeout(fd, 2000);
    uint8_t type = 0;
    void *reply = NULL;
    uint32_t len = 0;
    int ok = efs_fd_declare(fd) == EFS_OK && efs_send_msg(fd, EFS_MSG_RAFT_STATUS, NULL, 0) == 0 &&
             efs_recv_msg(fd, &type, &reply, &len) == 0 && type == EFS_MSG_RAFT_STATUS_REPLY && len == sizeof(*out);
    if (ok) {
        memcpy(out, reply, sizeof(*out));
        ok = out->rc == EFS_OK && out->ngroups <= EFS_RAFT_HOST_MAX_GROUPS;
    }
    free(reply);
    close(fd);
    return ok;
}

static const struct efs_raft_group_status *rebuild_group(const struct efs_msg_raft_status_reply *r, uint8_t group)
{
    for (uint32_t i = 0; i < r->ngroups; i++)
        if (r->groups[i].group == group && r->groups[i].hosted)
            return &r->groups[i];
    return NULL;
}

/* One look at the other members. 1 when each group has a majority of its voters, without this member, with a sound
 * engine that has applied what the group's leader had committed before they were asked again; else why says who not. */
static int rebuild_sources(const struct member_store *ms, struct efs_msg_raft_status_reply *st, char *why, size_t len)
{
    const struct efs_membership *all = &ms->members;
    uint64_t commit[2] = {0, 0}, term[2] = {0, 0};
    uint32_t voters[2] = {0, 0};
    const uint8_t groups[2] = {0, 2};

    for (uint32_t i = 0; i < all->count; i++) {
        if (all->m[i].id == ms->member_id || !rebuild_ask(&all->m[i], &st[i]))
            continue;
        for (int g = 0; g < 2; g++) {
            const struct efs_raft_group_status *gs = rebuild_group(&st[i], groups[g]);
            if (gs && gs->role == EFS_RAFT_LEADER && gs->term >= term[g]) {
                term[g] = gs->term;
                commit[g] = gs->commit_index;
                voters[g] = gs->voters;
            }
        }
    }
    size_t at = 0;
    int sound[2] = {0, 0};
    why[0] = 0;
    for (uint32_t i = 0; i < all->count && at < len; i++) {
        const struct efs_member *m = &all->m[i];
        if (m->id == ms->member_id)
            continue;
        if (!rebuild_ask(m, &st[i])) {
            at += (size_t)snprintf(why + at, len - at, "member %u (%s:%u) does not answer; ", m->id, m->addr, m->port);
            continue;
        }
        for (int g = 0; g < 2 && at < len; g++) {
            const struct efs_raft_group_status *gs = rebuild_group(&st[i], groups[g]);
            if (!voters[g] || !(voters[g] & (1u << (m->id - 1))))
                continue;
            if (!gs || gs->halted)
                at += (size_t)snprintf(why + at, len - at, "member %u (%s:%u) does not serve group %u (failed store or "
                        "halted); ", m->id, m->addr, m->port, groups[g]);
            else if (gs->resync_pending || gs->applied_index < commit[g])
                at += (size_t)snprintf(why + at, len - at, "member %u (%s:%u) has not caught up in group %u (applied "
                        "%llu of %llu%s): wait for it; ", m->id, m->addr, m->port, groups[g],
                        (unsigned long long)gs->applied_index, (unsigned long long)commit[g],
                        gs->resync_pending ? ", waiting for an image" : "");
            else
                sound[g]++;
        }
    }
    int ok = 1;
    for (int g = 0; g < 2; g++) {
        if (!voters[g]) {
            if (at < len)
                at += (size_t)snprintf(why + at, len - at, "group %u has no leader among the other members; ",
                        groups[g]);
            ok = 0;
        } else if (sound[g] < __builtin_popcount(voters[g]) / 2 + 1)
            ok = 0;
    }
    return ok;
}

/* K548: the rebuilt member copies its metadata from the others. With fewer than a majority of them sound, emptying
 * one more engine can leave nobody to copy from, so it is refused before anything is renamed. A rebuild that was
 * begun is finished without asking. */
static int rebuild_allowed(const char *store, char *why, size_t len)
{
    char path[EFS_MAX_PATH + 32], err[256];
    static uint8_t buf[EFS_IDENTITY_FILE_LEN + 1];
    static struct member_store ms;

    if (efs_kv_rebuild_pending(store) != 0)
        return 1; /* begun, or the store cannot be looked into: efs_kv_rebuild says which */
    snprintf(path, sizeof(path), "%s/owner.lock", store);
    int lock = open(path, O_RDWR | O_CLOEXEC);
    if (lock >= 0) {
        int running = flock(lock, LOCK_EX | LOCK_NB) != 0 && errno == EWOULDBLOCK;
        close(lock);
        if (running)
            return 1; /* efs_kv_rebuild says so, under the lock it takes */
    }
    snprintf(path, sizeof(path), "%s/identity.bin", store);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        if (errno == ENOENT)
            return 1; /* no identity: efs_kv_rebuild refuses it */
        snprintf(why, len, "%s cannot be opened: %s (errno %d)", path, strerror(errno), errno);
        return 0;
    }
    ssize_t got = read(fd, buf, sizeof(buf));
    close(fd);
    if (got < 0 || member_store_identity_decode(buf, (size_t)got, &ms, err, sizeof(err)) != EFS_OK) {
        snprintf(why, len, "%s cannot be read: the other members are not known", path);
        return 0;
    }
    if (ms.members.count < EFS_FORMATION_MIN) {
        snprintf(why, len, "%s names no formed cluster", path);
        return 0;
    }
    struct efs_msg_raft_status_reply *st = calloc(ms.members.count, sizeof(*st));
    if (!st) {
        snprintf(why, len, "no memory");
        return 0;
    }
    int ok = 0;
    /* a follower's applied index trails the leader's commit by a round trip while writes go on */
    for (int i = 0; i < 10 && !(ok = rebuild_sources(&ms, st, why, len)); i++)
        usleep(200 * 1000);
    free(st);
    return ok;
}

/* efsd --rebuild-kv STORAGE: K548, once, with the member stopped. Returns the exit status. */
static int rebuild_member_kv(const char *meta_root)
{
    char mdraft[EFS_MAX_PATH + 16], err[EFS_MAX_PATH + 256];
    snprintf(mdraft, sizeof(mdraft), "%s/mdraft", meta_root);
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "rebuild: this member's metadata is taken from the other two members; both must be up and their "
            "stores sound.\nrebuild: the old engine is kept at %s/kv.damaged and is never deleted by the server.\n"
            "rebuild: two engines are on this drive until you remove that directory by hand.\n", mdraft);
    char why[1024];
    if (!rebuild_allowed(mdraft, why, sizeof(why))) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "--rebuild-kv refused: %s. Nothing was changed.\n", why);
        return 1;
    }
    if (efs_kv_rebuild(mdraft, err, sizeof(err)) != EFS_OK) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "--rebuild-kv refused: %s\n", err);
        return 1;
    }
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "rebuild: done. Start the member as before; it takes each group's image from its leader.\n");
    return 0;
}

/* efsd --init-cluster ADDR:PORT STORAGE [ROOT...]: write the first member's identity, once, and exit. ROOT repeats a
 * storage root that is a plain directory beside mount points. Returns the exit status. */
static int init_new_cluster(struct efsd_server *s, const char *meta_root, uint32_t mode, const char **again,
                            int nagain)
{
    char mdraft[EFS_MAX_PATH + 16], err[1024], names[1024];
    snprintf(mdraft, sizeof(mdraft), "%s/mdraft", meta_root);
    int has_id = k498_there(mdraft, "identity.bin");
    if (has_id < 0)
        return 1;
    if (!has_id) {
        for (uint32_t i = 0; i < s->storage_path_count; i++) {
            int marked = k498_there(s->storage_paths[i], ".efs-engine");
            if (marked < 0)
                return 1;
            if (marked) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "--init-cluster refused: storage root %s is in use (it has a root marker); "
                        "nothing was changed\n", s->storage_paths[i]);
                return 1;
            }
        }
        for (uint32_t i = 0; i <= s->storage_path_count; i++) {
            const char *dir = i < s->storage_path_count ? s->storage_paths[i] : meta_root;
            int entries = dir_entries(dir, names, sizeof(names));
            if (entries < 0) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "%s: %s\n", dir, strerror(errno));
                return 1;
            }
            if (entries && !(!strcmp(dir, meta_root) && cut_short(meta_root, names))) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "--init-cluster refused: %s is not empty (%s); nothing was changed\n",
                        dir, names);
                return 1;
            }
        }
        /* Check each storage root and the separate --meta-storage directory, if given. */
        for (uint32_t i = 0; i <= s->storage_path_count; i++) {
            const char *dir = i < s->storage_path_count ? s->storage_paths[i] : s->meta_storage;
            if (!dir[0])
                continue;
            char path[2 * PATH_MAX];
            if (absolute_root(dir, path) != 0) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "%s: %s\n", dir, strerror(errno));
                return 1;
            }
            int repeated = 0;
            for (int k = 0; k < nagain; k++) {
                char given[2 * PATH_MAX]; /* "dir/" and a relative spelling repeat it too */
                repeated |= absolute_root(again[k], given) == 0 && !strcmp(given, path);
            }
            int missing = repeated ? 0 : under_missing_drive(path);
            if (missing < 0) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "the mount table cannot be read: %s\n", strerror(errno));
                return 1;
            }
            if (missing) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "--init-cluster refused: %s is not a mount point, and there are mount points "
                        "beside it or beside a directory above it: is its drive mounted? If it is meant to be a plain "
                        "directory, give its path once more by appending %s to the original command, "
                        "keeping all options; nothing was changed\n",
                        dir, dir);
                return 1;
            }
        }
    }
    if (mkdir_p(meta_root) != 0 && errno != EEXIST) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "mkdir meta-storage %s: %s\n", meta_root, strerror(errno));
        return 1;
    }
#if EFS_FAULTS
    member_store_fault_exit = server_test_member_exit;
#endif
    if (member_store_open_mode(&s->mstore, mdraft, mode, 1, 0, s->addr, s->port, err, sizeof(err)) != EFS_OK) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "member store refused: %s\n", err);
        return 1;
    }
    int created = s->mstore.created;
    unsigned long long cluster = (unsigned long long)s->mstore.cluster;
    const char *state = member_store_state_name(s->mstore.state);
    member_store_close(&s->mstore);
    if (!created) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "--init-cluster refused: %s already has a member identity (cluster %016llx), state %s; "
                "nothing was changed\n", mdraft, cluster, state);
        return 1;
    }
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "%s: founded cluster %016llx, this server is node 1. Run this once only; start this server "
            "from now on without --init-cluster.\n", mdraft, cluster);
    return 0;
}

int main(int argc, char **argv)
{
    efsd_malloc_setup();
    efs_version_check_argv("efsd", argc, argv);
    if (efs_help_requested(argc,argv)) { efs_cli_help(stdout,argv[0],NULL);return 0; }

    /* Install before any work — imagenet load has produced silent SIGSEGVs. */
    efsd_install_crash_handlers();
    efs_log_timestamps_install();
    /* A6: a removed setting (W153's EFS_MD_RAFT_N among them) is a stale
     * deployment input; stop before anything is served. */
    if (efs_env_removed_refuse("efsd"))
        return 1;
#if !EFS_FAULTS
    efs_faults_env_ignored("efsd");
#endif
    efs_settings_init(EFS_SETTINGS_DAEMON);
    if (efs_transport_startup("efsd") != EFS_OK)
        return 1;

    /* The 1024-fd soft cap put accept() into EMFILE backoff under conn
     * storms (~500 live conns + data files), which wedged new mounts and
     * resync fetches. Raise to the hard cap (524288) at startup. */
    {
        struct rlimit rl;
        if (getrlimit(RLIMIT_NOFILE, &rl) == 0 && rl.rlim_cur < rl.rlim_max) {
            rl.rlim_cur = rl.rlim_max;
            if (setrlimit(RLIMIT_NOFILE, &rl) != 0)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "setrlimit(RLIMIT_NOFILE) failed: %s\n",
                        strerror(errno));
        }
    }

    /* The signal handler may still refer to this during startup atexit. */
    static struct efsd_server server;
    server.nwriters = EFS_DEFAULT_WRITERS; /* eight durable I/O workers; --writers overrides */
    server.listen_fd = -1;
    g_server = &server;
    pthread_mutex_init(&server.lock, NULL);
    pthread_cond_init(&server.export_idle_cv, NULL);
    server_peer_pool_init();

    const char *pos[2 + EFS_MAX_STORAGE_PATHS], *listen_ep = NULL;
    int join = 0, init_cluster = 0, rebuild = 0, npos = 0;
    int metadata_only = 0;
    const char *storage_option = NULL;
    char seed_host[64] = "";
    uint16_t seed_port = 0;
    server.discovery_port = EFS_DISCOVERY_PORT;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--join") == 0) {
            join = 1;
        } else if (strcmp(argv[i], "--metadata-only") == 0) {
            metadata_only = 1;
        } else if (strcmp(argv[i], "--join-with-member-down") == 0) {
            g_join_member_down = 1;
        } else if (strcmp(argv[i], "--init-cluster") == 0) {
            init_cluster = 1;
        } else if (strcmp(argv[i], "--rebuild-kv") == 0) {
            rebuild = 1;
        } else if (strcmp(argv[i], "--listen") == 0 && i + 1 < argc) {
            listen_ep = argv[++i];
        } else if (strcmp(argv[i], "--discovery-port") == 0 && i + 1 < argc) {
            char *end = NULL;
            long v = strtol(argv[++i], &end, 10);
            if (!*argv[i] || *end || v < 0 || v > 65535) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "Invalid --discovery-port value (0..65535; 0 turns discovery off)\n");
                usage(argv[0]);
                return 1;
            }
            server.discovery_port = (uint16_t)v;
        } else if (strcmp(argv[i], "--discover-on") == 0 && i + 1 < argc) {
            snprintf(server.discover_on, sizeof(server.discover_on), "%s", argv[++i]);
        } else if (strcmp(argv[i], "--meta-storage") == 0 && i + 1 < argc) {
            storage_option = argv[i];
            strncpy(server.meta_storage, argv[++i],
                    sizeof(server.meta_storage) - 1);
            server.meta_storage[sizeof(server.meta_storage) - 1] = '\0';
        } else if (strcmp(argv[i], "--quota") == 0 && i + 1 < argc) {
            storage_option = argv[i];
            server.quota = efs_parse_quota(argv[++i]);
            if (server.quota == 0) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "Invalid --quota value\n");
                usage(argv[0]);
                return 1;
            }
        } else if (strcmp(argv[i], "--writers") == 0 && i + 1 < argc) {
            storage_option = argv[i];
            int n = atoi(argv[++i]);
            if (n < 0 || n > EFS_MAX_WRITERS) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "Invalid --writers value (0..%d total)\n",
                        EFS_MAX_WRITERS);
                usage(argv[0]);
                return 1;
            }
            server.nwriters = n;
            efs_setting_cmdline("--writers", (unsigned)n);
        } else if (strcmp(argv[i], "--perf") == 0) {
            storage_option = argv[i];
            server.perf = 1;
        } else if (strcmp(argv[i], "--strace") == 0) {
            storage_option = argv[i];
            server.strace = 1;
        } else if (strcmp(argv[i], "--help") == 0) {
            usage(argv[0]);
            return 0;
        } else if (!strcmp(argv[i], "--direct-io") || !strcmp(argv[i], "--no-direct-io")) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "%s was removed (D42): fragment I/O is always O_DIRECT; storage "
                    "that cannot do O_DIRECT is refused at startup\n", argv[i]);
            usage(argv[0]);
            return 1;
        } else if (!strcmp(argv[i], "--no-persist")) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "--no-persist was removed (D42): membership is always persisted\n");
            usage(argv[0]);
            return 1;
        } else if (!strcmp(argv[i], "--node-id") || !strcmp(argv[i], "--addr") ||
                   !strcmp(argv[i], "--port") || !strcmp(argv[i], "--storage")) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "%s was removed (K33): node ids come from the cluster; start a "
                    "node with efsd ADDR:PORT STORAGE (new cluster or restart) or efsd --join "
                    "[SEED] STORAGE (join)\n", argv[i]);
            usage(argv[0]);
            return 1;
        } else if (argv[i][0] == '-' && argv[i][1]) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Unknown argument: %s\n", argv[i]);
            usage(argv[0]);
            return 1;
        } else if (npos < (init_cluster ? 2 + EFS_MAX_STORAGE_PATHS : 2)) {
            pos[npos++] = argv[i];
        } else {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Unexpected argument: %s\n", argv[i]);
            usage(argv[0]);
            return 1;
        }
    }

    /* efsd --init-cluster ADDR:PORT STORAGE   once: make STORAGE a new cluster's first node, exit
     * efsd ADDR:PORT STORAGE      start a node that STORAGE already names
     * efsd --join [SEED] STORAGE  join (SEED, or discovery) or restart */
    const char *storage = NULL, *endpoint = NULL;
    if (rebuild) {
        if (!join && !init_cluster && npos == 1)
            storage = pos[0];
    } else if (join && npos == 2) {
        storage = pos[1];
        if (parse_host_port(pos[0], seed_host, sizeof(seed_host), &seed_port) != 0) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Invalid seed address: %s (want ADDR:PORT)\n", pos[0]);
            return 1;
        }
    } else if (join && npos == 1) {
        storage = pos[0];
    } else if (!join && (npos == 2 || (init_cluster && npos > 2))) {
        endpoint = pos[0];
        storage = pos[1];
    }
    if (!storage) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, join ? "Missing STORAGE: efsd --join [SEED] STORAGE\n"
                             : "Missing arguments: efsd ADDR:PORT STORAGE, or efsd --join "
                               "[SEED] STORAGE\n");
        usage(argv[0]);
        return 1;
    }
    if (g_join_member_down && !join) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "--join-with-member-down goes with --join\n");
        return 1;
    }
    if (init_cluster && join) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "--init-cluster makes a new cluster; it cannot be used with --join\n");
        return 1;
    }
    if (listen_ep && !join) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "--listen is for --join; a new cluster's node is given as ADDR:PORT\n");
        return 1;
    }
    if (listen_ep)
        endpoint = listen_ep;
    if (endpoint) {
        struct in_addr ia;
        if (parse_host_port(endpoint, server.addr, sizeof(server.addr), &server.port) != 0 ||
            inet_pton(AF_INET, server.addr, &ia) != 1 || ia.s_addr == htonl(INADDR_ANY)) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Invalid endpoint %s: want an IPv4 ADDR:PORT this node listens on\n",
                    endpoint);
            return 1;
        }
    }
    if (metadata_only) {
        if (!*storage || storage_option || strchr(storage, ',') || strlen(storage) >= sizeof(server.meta_storage)) {
            fprintf(stderr, "--metadata-only requires one control root and no storage options: refused %s\n",
                    storage_option ? storage_option : storage);
            return 1;
        }
        snprintf(server.meta_storage, sizeof(server.meta_storage), "%s", storage);
    } else {
        if (parse_storage_arg(&server, storage) != 0 || server.storage_path_count == 0) {
            fprintf(stderr, "Invalid STORAGE: %s\n", storage);
            usage(argv[0]);
            return 1;
        }
        snprintf(server.storage_path, sizeof(server.storage_path), "%s", server.storage_paths[0]);
    }

    /* Before anything is written: an existing identity of another version or mode. */
    uint32_t mode = metadata_only ? EFS_MEMBER_MODE_METADATA : EFS_MEMBER_MODE_FULL;
    const char *meta_root = server.meta_storage[0] ? server.meta_storage : server.storage_path;
    char mdraft[EFS_MAX_PATH + 16], err[1024];
    snprintf(mdraft, sizeof(mdraft), "%s/mdraft", meta_root);
    int mode_change = 0;
    /* Check every root before changing any. Only the identity this server will
     * actually open can change mode, never one hidden by --meta-storage. */
    for (uint32_t i = 0; i <= server.storage_path_count; i++) {
        const char *root = i < server.storage_path_count ? server.storage_paths[i] : server.meta_storage;
        if (!*root)
            continue;
        int primary = i == (server.meta_storage[0] ? server.storage_path_count : 0);
        char control[EFS_MAX_PATH + 16];
        int change;
        snprintf(control, sizeof(control), "%s/mdraft", root);
        if (member_store_identity_check(control, mode, join && primary, &change, err, sizeof(err)) != EFS_OK) {
            fprintf(stderr, "member store refused: %s\n", err);
            return 1;
        }
        if (primary) {
            mode_change = change;
        } else if (server.meta_storage[0] || join || k498_there(mdraft, "identity.bin") > 0) {
            /* With the roots swapped on a plain restart the root-set check
             * below names the wrong order. Never hide another identity. */
            int other = k498_there(control, "identity.bin");
            if (other < 0)
                return 1;
            if (other) {
                struct stat a, b;
                if (stat(control, &a) || stat(mdraft, &b) ||
                    a.st_dev != b.st_dev || a.st_ino != b.st_ino) {
                    fprintf(stderr, "member store refused: %s holds another member identity "
                            "outside the selected control directory %s\n", control, mdraft);
                    return 1;
                }
            }
        }
    }
    if (mode_change) {
        /* Keep owner.lock through root preparation and the identity rewrite. If killed
         * after clearing a full root, the old JOINING identity still allows either retry. */
        char removed[128] = "";
        if (member_store_prepare_mode_change(&server.mstore, mdraft, mode, metadata_only ? storage : NULL,
                                             removed, sizeof(removed), err, sizeof(err)) != EFS_OK) {
            fprintf(stderr, "member store refused: %s%s%s\n", err, removed[0] ? "; already removed:" : "", removed);
            return 1;
        }
        fprintf(stderr, "member store: %s holds no membership record; it now joins as %s%s%s\n", mdraft,
                member_mode_name(mode), removed[0] ? "; removed what its full start left:" : "", removed);
        server_test_member_exit("after-mode-clear");
    }
    if (metadata_only) {
        int rc = member_store_metadata_root_check(storage);
        if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) {
            fprintf(stderr, "metadata-only control root refused: %s\n", storage);
            return 1;
        }
    }

    /* Line-buffer early so join/listen banners show up in harness logs promptly. */
    setlinebuf(stdout);
    setlinebuf(stderr);

    char perf_path[8192];
    perf_path[0] = '\0';
    if (server.perf) {
        const char *pp = getenv("EFS_PERF_PATH");
        if (pp && *pp)
            snprintf(perf_path, sizeof(perf_path), "%s", pp);
        else
            snprintf(perf_path, sizeof(perf_path), "%s/log/perf.data", server.storage_path);
    }
    char strace_path[8192];
    strace_path[0] = '\0';
    if (server.strace) {
        const char *sp = getenv("EFS_STRACE_PATH");
        if (sp && *sp)
            snprintf(strace_path, sizeof(strace_path), "%s", sp);
        else
            snprintf(strace_path, sizeof(strace_path), "%s/log/strace.txt", server.storage_path);
    }

    /* K498: forming a cluster is a one-time act. A start on a store that names no member (an empty drive, a
     * directory under a drive that did not mount) must not become a new cluster's first node. Before anything is
     * created, so a refusal leaves the directory as it was. */
    if (rebuild)
        return rebuild_member_kv(server.meta_storage[0] ? server.meta_storage : server.storage_path);
    if (!join) {
        if (init_cluster)
            return init_new_cluster(&server, meta_root, mode, pos + 2, npos - 2);
        int has_id = k498_there(meta_root, "mdraft/identity.bin");
        /* An identity under another listed root: the roots are in the wrong order, and the root-set check says so. */
        for (uint32_t i = 0; !has_id && !server.meta_storage[0] && i < server.storage_path_count; i++)
            has_id = k498_there(server.storage_paths[i], "mdraft/identity.bin");
        if (has_id < 0)
            return 1;
        if (!has_id) {
            /* A store that holds data keeps its own words: it lost its identity, it is not a new server. */
            char mdraft[EFS_MAX_PATH + 16], err[1024];
            snprintf(mdraft, sizeof(mdraft), "%s/mdraft", meta_root);
            if (member_store_lost_identity(mdraft, err, sizeof(err)) != EFS_OK) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "member store refused: %s\n", err);
                return 1;
            }
            for (uint32_t i = 0; i < server.storage_path_count; i++) {
                int marked = k498_there(server.storage_paths[i], ".efs-engine");
                if (marked > 0)
                    /* sync: startup, before the reporter exists */
                    fprintf(stderr, "%s holds EFS data but no member identity (%s/identity.bin); nothing was "
                            "changed\n", server.storage_paths[i], mdraft);
                if (marked)
                    return 1;
            }
            /* sync: startup, before the reporter exists */
            fprintf(stderr,
                    "%s has no member identity, so this server is not a member of any cluster.\n"
                    "If this server was a member before, its store is missing: check that its drives are mounted "
                    "at %s%s%s. If the store is lost, do not use --init-cluster (it would found a second, separate "
                    "cluster), and do not join it as a new server: this version rebuilds nothing onto it and cannot "
                    "remove the lost member. Keep the other members running; see the operations guide, 'A member "
                    "whose store is lost'.\n"
                    "To add a new server to an existing cluster: efsd --join SEED STORAGE.\n"
                    "Only for the first server of a new cluster, once: efsd --init-cluster ADDR:PORT STORAGE.\n",
                    meta_root, meta_root, server.meta_storage[0] && !metadata_only ? " and at " : "",
                    server.meta_storage[0] && !metadata_only ? storage : "");
            return 1;
        }
    }

    /* K494: an identity kept apart (--meta-storage) outlives a drive not mounted at boot, whose mount point's
     * directory is then empty. Such a member would mark it as new roots and hold nothing it held, so it is refused
     * before anything is created there. Roots are marked before an identity exists, so no first start cut short
     * leaves a formed or promised one beside unmarked roots. */
    if (!metadata_only) {
        int was = member_store_recorded_state(mdraft);
        if ((was == (int)EFS_MEMBER_FORMED || was == (int)EFS_MEMBER_PROMISED) &&
            server_storage_roots_unmarked(&server)) {
            for (uint32_t pi = 0; pi < server.storage_path_count; pi++)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "storage: %s has no root marker\n", server.storage_paths[pi]);
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "storage: %s holds a member of a formed cluster and no storage directory "
                    "has a root marker: refusing startup (is the drive mounted?). Mount the member's "
                    "drives and start again; a drive that is gone cannot be replaced in place\n", mdraft);
            return 1;
        }
    }

    /* Install both dispositions before changing any PUT durability
     * records, and keep them through join and the serving transition. */
    struct sigaction stop_action = { .sa_handler = sigint_handler };
    sigemptyset(&stop_action.sa_mask);
    if (sigaction(SIGINT, &stop_action, NULL) ||
        sigaction(SIGTERM, &stop_action, NULL)) {
        perror("startup signal handlers");
        return 1;
    }
    if (__atomic_load_n(&g_stop_signal_ms, __ATOMIC_ACQUIRE))
        return 1;
    if (efs_metrics_start()) {
        fprintf(stderr, "metrics: invalid mode or unavailable new snapshot path\n");
        return 1;
    }

    if (!metadata_only) {
        /* A retry already owns a JOINING identity. Persist the full mode
         * before making full-only files, so a crash cannot strand those
         * files beside a metadata-only identity. Fresh joins still wait
         * for storage initialization before creating an identity. */
        if (mode_change && member_store_finish_mode_change(&server.mstore, mode, err, sizeof(err)) != EFS_OK) {
            fprintf(stderr, "member store refused: %s\n", err);
            return 1;
        }
        for (uint32_t pi = 0; pi < server.storage_path_count; pi++) {
            if (mkdir_p(server.storage_paths[pi]) != 0 && errno != EEXIST) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "mkdir storage %s: %s\n", server.storage_paths[pi],
                        strerror(errno));
                return 1;
            }
            char subdir[8192];
            snprintf(subdir, sizeof(subdir), "%s/data", server.storage_paths[pi]);
            mkdir_p(subdir);
            /* D42: fragments are O_DIRECT only. Refuse a root whose filesystem
             * cannot do it; never fall back to buffered I/O. */
            char why[EFS_MAX_PATH + 160];
            if (server_storage_direct_io_check(subdir, why, sizeof(why)) != EFS_OK) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "storage root %s refused: fragment I/O requires O_DIRECT (%s)\n",
                        server.storage_paths[pi], why);
                return 1;
            }
            snprintf(subdir, sizeof(subdir), "%s/meta", server.storage_paths[pi]);
            mkdir_p(subdir);
            snprintf(subdir, sizeof(subdir), "%s/log", server.storage_paths[pi]);
            mkdir_p(subdir);
        }
        if (server_storage_roots_init(&server) != EFS_OK) return 1;
        if (server_put_sync_init(&server) != EFS_OK) return 1;
        if (atexit(server_put_sync_abandon)) {
            fprintf(stderr, "cannot register pre-serving PUT sync cleanup\n");
            return 1;
        }
        if (__atomic_load_n(&g_stop_signal_ms, __ATOMIC_ACQUIRE))
            return 1;
        {
            /* Roots carrying these retired markers may hold a target write in
             * flight that this build cannot finish or collect: refuse them. */
            const char *markers[]={"repair-active","repair-store","repair-job"};
            for(unsigned i=0;i<sizeof(markers)/sizeof(markers[0]);i++) {
                char marker_path[EFS_MAX_PATH+80];struct stat marker_stat;
                int nn=snprintf(marker_path,sizeof(marker_path),"%s/meta/%s",server.storage_paths[0],markers[i]);
                if(nn<0 || (size_t)nn>=sizeof(marker_path))return 1;
                if(!lstat(marker_path,&marker_stat) || errno!=ENOENT) {
                    /* sync: startup, before the reporter exists */
                    fprintf(stderr,"storage: %s holds unsupported state %s; refusing\n",
                            server.storage_paths[0],markers[i]);return 1;
                }
            }
        }
    }

    /* Own the member store before anything else touches it, then advance
     * the durable boot counter (the incarnation, the Raft boot id) before
     * anything is served. A refusal leaves the store as it was. K33: a
     * fresh store started with --join becomes a joining store (no node id);
     * a seed is made by --init-cluster above. */
    /* a --meta-storage root that is not there yet, or a metadata-only member's */
    if (mkdir_p(meta_root) != 0 && errno != EEXIST) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "mkdir meta-storage %s: %s\n", meta_root, strerror(errno));
        return 1;
    }
#if EFS_FAULTS
    member_store_fault_exit = server_test_member_exit;
#endif
    int open_rc = EFS_OK;
    if (!mode_change)
        open_rc = member_store_open_mode(&server.mstore, mdraft, mode, 0, 0, server.addr, server.port, err, sizeof(err));
    else if (metadata_only)
        open_rc = member_store_finish_mode_change(&server.mstore, mode, err, sizeof(err));
    if (open_rc != EFS_OK) {
        fprintf(stderr, "member store refused: %s\n", err);
        return 1;
    }
    server.member_mode = server.mstore.mode;
    efs_delegation_never = server.member_mode == EFS_MEMBER_MODE_METADATA;
    {
        /* Looked at under the store lock, which --rebuild-kv holds while it works. */
        if (efs_kv_rebuild_pending(mdraft) != 0) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "member store refused: %s holds an unfinished rebuild; run efsd --rebuild-kv again\n",
                    mdraft);
            member_store_close(&server.mstore);
            return 1;
        }
        struct member_store *ms = &server.mstore;
        if (!join && ms->state == EFS_MEMBER_JOINING) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "member store refused: %s was started with --join and is not a "
                    "member yet; start it again with efsd --join [SEED] %s\n", mdraft, storage);
            member_store_close(ms);
            return 1;
        }
        if (ms->state != EFS_MEMBER_JOINING) {
            if (server.port && (server.port != ms->port || strcmp(server.addr, ms->addr))) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "member store refused: %s is node %u at %s:%u of cluster "
                        "%016llx; this command names %s:%u (a member keeps its endpoint)\n",
                        mdraft, ms->member_id, ms->addr, ms->port,
                        (unsigned long long)ms->cluster, server.addr, server.port);
                member_store_close(ms);
                return 1;
            }
        }
        /* Validate the command and own the store before starting a new
         * incarnation. A refused endpoint keeps the previous exit report. */
        char exit_record[8192];
        snprintf(exit_record, sizeof(exit_record), "%s/" EFS_SHUTDOWN_EXIT_RECORD,
                 metadata_only ? mdraft : server.storage_path);
        if (unlink(exit_record) && errno != ENOENT) {
            fprintf(stderr, "member store refused: cannot clear %s: %s\n", exit_record, strerror(errno));
            member_store_close(ms);
            return 1;
        }
        struct timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        uint64_t fresh = ((uint64_t)getpid() << 32) ^ ((uint64_t)ts.tv_sec << 16) ^
                         (uint64_t)ts.tv_nsec;
        if (member_store_boot(&server.mstore, fresh, &server.incarnation, err,
                              sizeof(err)) != EFS_OK) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "member store refused: %s\n", err);
            member_store_close(&server.mstore);
            return 1;
        }
        if (ms->state != EFS_MEMBER_JOINING) {
            server.id = ms->member_id;
            snprintf(server.addr, sizeof(server.addr), "%s", ms->addr);
            server.port = ms->port;
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "node %u: store %s, %s:%u, cluster %016llx, incarnation %llu%s, %s",
                    server.id, mdraft, server.addr, server.port, (unsigned long long)ms->cluster,
                    (unsigned long long)server.incarnation,
                    ms->created ? " (initialized now)" : "", member_store_state_name(ms->state));
            if (ms->state == EFS_MEMBER_FORMED)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, " (%u committed members)\n", ms->members.count);
            else if (ms->state == EFS_MEMBER_PROMISED)
                /* sync: startup, before the reporter exists */
                fprintf(stderr, " (formation proposal of %u members)\n", ms->members.count);
            else
                /* sync: startup, before the reporter exists */
                fprintf(stderr, " (new cluster: forms automatically once two nodes started "
                        "with --join have joined)\n");
        } else {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "store %s: joining (no node id yet), store %016llx, incarnation "
                    "%llu%s\n", mdraft, (unsigned long long)ms->token,
                    (unsigned long long)server.incarnation,
                    ms->created ? " (initialized now)" : "");
            /* K33 test hook: a joining identity persisted, no HELLO sent. */
            server_test_member_exit("before-hello");
            int jr = join_as_new(&server, seed_host[0] ? seed_host : NULL, seed_port,
                                 listen_ep != NULL);
            if (jr) {
                if (server.listen_fd >= 0)
                    close(server.listen_fd);
                member_store_close(ms);
                return jr == 2 ? 0 : 1;
            }
        }
    }

    server.nodes[0].id = server.id;
    strncpy(server.nodes[0].addr, server.addr, sizeof(server.nodes[0].addr) - 1);
    server.nodes[0].port = server.port;
    server_format_storage_paths(&server, server.nodes[0].storage_path,
                                sizeof(server.nodes[0].storage_path));
    server.nodes[0].quota = server.quota;
    server.nodes[0].used = 0;
    server.nodes[0].token = server.mstore.token;
    server.node_count = 1;

    server_load_nodes(&server);
    if (server.mstore.state == EFS_MEMBER_FORMED)
        server_nodes_keep_members(&server, &server.mstore.members);

    /* Refresh this process's row by id — never smash nodes[0], which may be a peer
     * after load (that bug duplicated one id and dropped another). */
    server_sync_local_membership(&server);
    if (!metadata_only) {
        /* Fail closed before exposing an endpoint. Existing fragment usage is
         * inventoried once per root for both the local counter and safe quota.
         * usage.bin is advisory, so neither result may skip the full inventory. */
        struct timespec inventory_start, inventory_end;
        clock_gettime(CLOCK_MONOTONIC, &inventory_start);
        uint64_t root_usage[EFS_MAX_STORAGE_PATHS], safe_quota;
        if (server_compute_roots_usage(&server, root_usage) != EFS_OK) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "%s\n", server_stop_requested() ? "startup cancelled before serving" :
                    "Storage quota: cannot inventory storage roots; refusing startup");
            return 1;
        }
        uint64_t local_usage = 0;
        for (uint32_t i = 0; i < server.storage_path_count; i++) {
            if (root_usage[i] >= UINT64_MAX - local_usage) {
                /* sync: startup, before the reporter exists */
                fprintf(stderr, "Storage quota: inventory overflow; refusing startup\n");
                return 1;
            }
            local_usage += root_usage[i];
        }
        clock_gettime(CLOCK_MONOTONIC, &inventory_end);
        int64_t inventory_ms = (int64_t)(inventory_end.tv_sec - inventory_start.tv_sec) * 1000 +
                               (inventory_end.tv_nsec - inventory_start.tv_nsec) / 1000000;
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "storage-inventory: roots=%u used=%llu elapsed_ms=%lld\n",
                server.storage_path_count, (unsigned long long)local_usage,
                (long long)inventory_ms);
        if (__atomic_load_n(&g_stop_signal_ms, __ATOMIC_ACQUIRE)) {
            fprintf(stderr, "startup cancelled before serving\n");
            return 1;
        }
        struct efs_storage_fs_budget fs_budget[EFS_MAX_STORAGE_PATHS];
        uint32_t fs_budgets = 0;
        if (efs_storage_safe_quota_detail(server.storage_paths, root_usage,
                                          server.storage_path_count, &safe_quota,
                                          fs_budget, &fs_budgets)) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Storage quota: cannot establish safe headroom; refusing startup\n");
            return 1;
        }
        /* The exact inputs of the estimate, one line per backing filesystem:
         * the automatic quota is a function of this sample, not of the free
         * space a later observer sees. */
        for (uint32_t i = 0; i < fs_budgets; i++)
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "storage-budget: fs=%u total=%llu available=%llu used=%llu budget=%llu\n",
                    i, (unsigned long long)fs_budget[i].total,
                    (unsigned long long)fs_budget[i].available,
                    (unsigned long long)fs_budget[i].used,
                    (unsigned long long)fs_budget[i].budget);
        const double gib = (double)(UINT64_C(1) << 30);
        const double tib = (double)(UINT64_C(1) << 40);
        const char *maximum_unit = safe_quota >= (UINT64_C(1) << 40) ? "TiB" : "GiB";
        double maximum_scale = safe_quota >= (UINT64_C(1) << 40) ? tib : gib;
        const char *quota_unit = server.quota >= (UINT64_C(1) << 40) ? "TiB" : "GiB";
        double quota_scale = server.quota >= (UINT64_C(1) << 40) ? tib : gib;
        if (server.quota > safe_quota) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Storage quota %.2f %s exceeds safe maximum %.2f %s; refusing startup\n",
                    (double)server.quota / quota_scale, quota_unit,
                    (double)safe_quota / maximum_scale, maximum_unit);
            return 1;
        }
        int automatic_quota = server.quota == 0;
        if (automatic_quota) {
            server.quota = safe_quota;
            quota_unit = maximum_unit;
            quota_scale = maximum_scale;
        }
        pthread_mutex_lock(&server.lock);
        struct efs_node *local = server_local_node(&server);
        if (!local) {
            pthread_mutex_unlock(&server.lock);
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Storage quota: local member unavailable; refusing startup\n");
            return 1;
        }
        local->used = local_usage;
        pthread_mutex_unlock(&server.lock);
        server_sync_local_membership(&server);
        server_usage_save(&server);
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "Storage quota: %s %.2f %s (safe maximum %.2f %s; reserve 20%%, minimum 1 GiB per filesystem)\n",
                automatic_quota ? "automatic" : "explicit",
                (double)server.quota / quota_scale, quota_unit,
                (double)safe_quota / maximum_scale, maximum_unit);

        /* W124: the reclaim journal is verified and replayed (fences installed,
         * pending bytes credited against the fresh inventory) before any fragment
         * write can arrive. A damaged journal fails closed, not startup. */
        if (server_reclaim_init(&server) != EFS_OK) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "reclaim: cannot initialize reclaim journal; refusing startup\n");
            return 1;
        }
    }

    /* Start listening first. If the configured address/port cannot be bound,
       fail immediately before contacting peers. */
    if (server.listen_fd < 0)
        server.listen_fd = efs_listen_tcp(server.addr, server.port, EFS_LISTEN_BACKLOG);
    if (server.listen_fd < 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "Failed to listen on %s:%u: %s\n",
                server.addr, server.port, strerror(errno));
        return 1;
    }

    /* SIGTERM may run on a handler rather than interrupt main's accept.
     * Poll bounds flag observation; nonblocking accept cannot outwait it. */
    int listen_flags = fcntl(server.listen_fd, F_GETFL, 0);
    if (listen_flags < 0 || fcntl(server.listen_fd, F_SETFL,
                                  listen_flags | O_NONBLOCK) < 0) {
        perror("nonblocking listener");
        close(server.listen_fd);
        return 1;
    }

    /* K33: whom to say HELLO to. A formed member with persisted peers
     * rejoins through them (the seed may be gone); otherwise the seed it
     * was given, the peer that admitted it, or (promised) the proposal's
     * seed. Until its store learned a committed revision naming it, it
     * keeps saying HELLO. */
    char chost[64] = "";
    uint16_t cport = 0;
    int rejoin_needed = 0;
    if (seed_host[0]) {
        snprintf(chost, sizeof(chost), "%s", seed_host);
        cport = seed_port;
    } else if (server.rejoin_addr[0]) {
        snprintf(chost, sizeof(chost), "%s", server.rejoin_addr);
        cport = server.rejoin_port;
    } else if (server.mstore.state == EFS_MEMBER_PROMISED && server.id != 1) {
        snprintf(chost, sizeof(chost), "%s", server.mstore.members.m[0].addr);
        cport = server.mstore.members.m[0].port;
    }
    if (chost[0] && (server.mstore.state != EFS_MEMBER_FORMED || server.node_count <= 1)) {
        int joined = server_join_cluster(&server, chost, cport);
        if (joined == EFS_JOIN_REFUSED_FORMED) {
            close(server.listen_fd);
            return 1;
        }
        if (joined == 0)
            server_save_nodes(&server);
        else if (joined != EFS_JOIN_PENDING)
            /* sync: startup, before the reporter exists */
            fprintf(stderr,
                    "Could not reach %s:%u; starting and retrying in background\n", chost, cport);
        if (joined != 0 || !server_raft_host_formed()) {
            snprintf(server.rejoin_addr, sizeof(server.rejoin_addr), "%s", chost);
            server.rejoin_port = cport;
            rejoin_needed = 1;
        }
    } else if (server.node_count > 1) {
        /* K33: a formed member restarts from its committed record; the
         * HELLO to its persisted peers only refreshes their tables. It runs
         * in the background: said here, before this node accepts, it waited
         * up to 30 s on each peer that was itself starting (a whole-cluster
         * restart chained those waits past a minute;
         * tests/test_k33_payload.py). */
        server.rejoin_addr[0] = '\0';
        server.rejoin_announce = 1;
        rejoin_needed = 1;
    } else {
        server_save_nodes(&server);
    }

    /* Do not rebuild 2+1 meta pages on this thread. A large export (tens of
     * thousands of pages) used to block accept() for minutes after a bounce,
     * so joiners never came up and the client timed out every GET. Catch-up
     * rebuilds in the background; GET_CHUNK is served from disk immediately. */

    if (!startup_begin_running(&server)) {
        fprintf(stderr, "startup cancelled before serving\n");
        return 1;
    }
    /* Past this point use the serving shutdown path. A concurrent stop
     * leaves running false and cannot enter the accept loop. */
    if (!metadata_only && server_put_sync_serving() != EFS_OK) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "store: cannot write a durability record; not serving\n");
        return 1;
    }
    if (!metadata_only && server_writer_pool_start(&server) != 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "Failed to start writer pool (%d threads, %u paths)\n",
                server.nwriters, server.storage_path_count);
        return 1;
    }
    server_start_heartbeat(&server);
    if (server_raft_host_start(&server) != 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "raft-host: start failed\n");
        server_stop_heartbeat(&server);
        if (!metadata_only) server_writer_pool_stop(&server);
        return 1;
    }
    if (!metadata_only && server_packer_start(&server) != 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "packer: start failed\n");
        server_stop_heartbeat(&server);
        server_raft_host_stop();
        server_writer_pool_stop(&server);
        return 1;
    }
    /* K36: after an unclean stop the roots stay fenced until verified
     * recovery proves the store; it needs the metadata groups, so it starts
     * once they run and serves in the background. */
    if (!metadata_only && server_recovery_start(&server) != EFS_OK)
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "recovery: cannot start; the store stays fenced\n");
    /* The rejoin thread owns shared state until bounded shutdown joins it:
     * launch only after running and the Raft/storage owners are initialized. */
    if (rejoin_needed) server_start_rejoin(&server);
    if (server.discovery_port) {
        if (efs_disc_responder_start(server.discovery_port, discovery_info) != 0)
            efs_telemetry_log(0, "discovery: cannot answer on UDP port %u: %s; joiners must name a "
                    "seed (efsd --join ADDR:PORT STORAGE)\n", server.discovery_port,
                    strerror(errno));
        else
            efs_telemetry_log(0, "discovery: answering on UDP port %u\n", server.discovery_port);
    }

    if (metadata_only) {
        char ver[256];
        printf("%s, build=%s: node %u listening on %s:%u, metadata-only control=%s\n",
               efs_version_string("efsd", ver, sizeof(ver)), EFS_BUILD_ID,
               server.id, server.addr, server.port, server.meta_storage);
    } else {
        const char *stripe = (server.storage_path_count > 1) ? "leastq" : "none";
        char storage_disp[EFS_MAX_PATH];
        uint64_t used_disp = 0;
        server_format_storage_paths(&server, storage_disp, sizeof(storage_disp));
        /* The rejoin thread may already be rewriting the node table under
         * server.lock (TSan): read the local row under it. */
        pthread_mutex_lock(&server.lock);
        struct efs_node *local = server_local_node(&server);
        if (local)
            used_disp = local->used;
        pthread_mutex_unlock(&server.lock);
        char ver[256];
        printf("%s, build=%s: node %u listening on %s:%u, storage=%s "
               "(%u paths, stripe=%s), used=%llu, quota=%llu, direct_io=on, "
               "writers=%d shared\n",
               efs_version_string("efsd", ver, sizeof(ver)), EFS_BUILD_ID,
               server.id, server.addr, server.port, storage_disp,
               server.storage_path_count, stripe,
               (unsigned long long)used_disp,
               (unsigned long long)server.quota,
               server.nwriters);
    }
    fflush(stdout);

    if (server.perf) {
        g_perf_pid = efs_start_perf_recorder(getpid(), perf_path);
        if (g_perf_pid < 0) {
            efs_telemetry_log(0, "Warning: could not start perf recorder; continuing without profiling\n");
        }
    }
    if (server.strace) {
        g_strace_pid = efs_start_strace_recorder(getpid(), strace_path);
        if (g_strace_pid < 0)
            efs_telemetry_log(0, "Warning: could not start strace; continuing without it\n");
        else
            efs_telemetry_log(0, "efsd strace pid=%d -> %s\n", (int)g_strace_pid, strace_path);
    }

    g_member_server = &server;
    server_member_declared_hook = member_declared;
    {
        /* What the member allowance needs: the ordinary places, and per peer the connections accepted from it, the
         * pool's own to it and its waiting places, plus the listener; store files come on top. A warning only. */
        struct rlimit rl;
        unsigned long long per_peer = 2 * EFS_MEMBER_CONNS_PER_PEER + EFS_MEMBER_WAIT_PER_PEER,
                           now_need = EFS_SERVER_MAX_CONNS + 1 + per_peer * member_peers(),
                           full_need = EFS_SERVER_MAX_CONNS + 1 + per_peer * (EFS_MAX_NODES - 1);
        if (getrlimit(RLIMIT_NOFILE, &rl) == 0 && rl.rlim_cur < full_need)
            efs_telemetry_log(0, "member-pool: descriptor limit %llu; needed %llu for the members now, %llu for %d "
                              "(store files not counted)\n",
                              (unsigned long long)rl.rlim_cur, now_need, full_need, EFS_MAX_NODES);
    }

    while (__atomic_load_n(&server.running, __ATOMIC_ACQUIRE)) {
        struct pollfd fds[1 + EFS_MEMBER_WAIT_MAX];
        int wait_ms = wait_expire();
        unsigned waiting = g_nwait;
        fds[0] = (struct pollfd){ .fd = server.listen_fd, .events = POLLIN };
        for (unsigned i = 0; i < waiting; i++)
            fds[1 + i] = (struct pollfd){ .fd = g_wait[i].fd, .events = POLLIN };
        int ready = poll(fds, 1 + waiting, wait_ms);
        if (!__atomic_load_n(&server.running, __ATOMIC_ACQUIRE))
            break;
        accept_starved_flush(); /* a change held back is printed with nobody dialing too */
        if (ready < 0) {
            if (errno == EINTR) continue;
            efs_telemetry_log(0, "listener poll: %s\n", strerror(errno));
            break;
        }
        /* Downwards: wait_ready() moves the last place into the one it frees. */
        for (unsigned i = waiting; ready > 0 && i-- > 0;)
            if (fds[1 + i].revents)
                wait_ready(i);
        if (!ready) {
            int cause = __atomic_load_n(&g_accept_starved, __ATOMIC_ACQUIRE); /* nobody is dialing: has the cause ended? */
            if (cause == STARVED_FDS) {
                int probe = dup(server.listen_fd);
                if (probe >= 0) {
                    close(probe);
                    accept_starved_set(STARVED_NONE, "descriptor free");
                }
            } else if (cause == STARVED_CAP && ordinary_conns() < EFS_SERVER_MAX_CONNS) {
                accept_starved_set(STARVED_NONE, "under the connection cap");
            }
            continue;
        }
        if (!(fds[0].revents & (POLLIN | POLLERR | POLLHUP | POLLNVAL)))
            continue;
        struct sockaddr_storage addr;
        socklen_t addrlen = sizeof(addr);
        int fd = accept(server.listen_fd, (struct sockaddr *)&addr, &addrlen);
        if (fd < 0) {
            if (errno == EAGAIN || errno == EWOULDBLOCK) continue;
            if (errno == EINTR) {
                /* SIGINT/SIGTERM clear running. Leaving the loop is
                 * what runs the bounded stop; staying here left efsd
                 * up and the perf file without a footer. */
                if (!__atomic_load_n(&server.running, __ATOMIC_ACQUIRE))
                    break;
                continue;
            }
            /* EMFILE/ENFILE: do not tear down the accept loop — back off so
             * existing handlers can finish and free fds, then resume. */
            if (errno == EMFILE || errno == ENFILE || errno == ENOBUFS ||
                errno == ENOMEM) {
                if (!server_accept_starved()) /* the state's own line says the rest; this one retries every 10 ms */
                    efs_telemetry_log(0,
                            "accept: %s (live_conns=%d); backing off\n",
                            strerror(errno), __sync_add_and_fetch(&g_live_conns, 0));
                accept_starved_set(errno == EMFILE ? STARVED_FDS : STARVED_MEM, strerror(errno));
                usleep(10 * 1000);
                continue;
            }
            if (errno != EINVAL)
                efs_telemetry_log(0, "accept: %s\n", strerror(errno));
            break;
        }

        /* Some platforms inherit the listener's nonblocking flag. Handler
         * framing expects blocking accepted sockets with explicit deadlines. */
        int accepted_flags = fcntl(fd, F_GETFL, 0);
        if (accepted_flags < 0 || fcntl(fd, F_SETFL,
                                       accepted_flags & ~O_NONBLOCK) < 0) {
            close(fd);
            continue;
        }

        if (ordinary_conns() >= EFS_SERVER_MAX_CONNS) {
            /* No pause here: each turn takes one pending connection and then blocks in poll(), and a pause would
             * hold up the next member's. */
            if (!wait_add(fd)) {
                close(fd);
                accept_starved_set(STARVED_CAP, "connection cap");
            }
            continue;
        }

        accept_starved_set(STARVED_NONE, "accepted");
        conn_start(fd, 0);
    }
    while (g_nwait) {
        close(g_wait[0].fd);
        wait_drop(0);
    }

    if (server.listen_fd >= 0) {
        close(server.listen_fd);
        server.listen_fd = -1;
    }
    /* The recorders stop in the first teardown phase, inside the deadline. */
    uint64_t stop_t0 = __atomic_load_n(&g_stop_signal_ms, __ATOMIC_ACQUIRE);
    if (!stop_t0)
        stop_t0 = shutdown_now_ms(); /* the accept loop ended without a signal */
    int exit_rc = shutdown_bounded(&server, stop_t0);
    if (!exit_rc && __atomic_load_n(&server.join_refused, __ATOMIC_ACQUIRE))
        exit_rc = 1; /* K33: refused by the cluster, as at the first HELLO */
    /* The rejoin thread and heartbeat were joined inside the bounded stop
     * before exports are freed. server.lock lives as long as the process. */
    for (uint32_t i = 0; i < server.export_count; i++)
        efs_export_free(&server.exports[i]);
    return exit_rc;
}
