/* efs-fuse: POSIX locks and FUSE init. */
#include "fuse_internal.h"
#include "plock_init.h"
#include "support.h"
#include "open.h"
#include "append.h"
#include "efs/lock.h"

/* In-memory POSIX byte-range locks. Overlapping exclusive ranges conflict
 * even for the same lock-owner: that matches the suite (two fds, one
 * process) and is how we tell a real lock from a FUSE no-op. */
struct efs_plock {
    efs_ino_t ino;
    uint64_t owner;
    off_t start;
    off_t end;
    int type;
    uint64_t seq; /* g_plock_seq when the row was made: a release removes only rows it knew of */
    struct efs_plock *next;
};

static pthread_mutex_t g_plock_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_plock_cv = PTHREAD_COND_INITIALIZER;
static struct efs_plock *g_plocks;
static uint64_t g_plock_seq;

/* K226: one mark per (inode, lock owner) that asked for a record lock since its locks on the file were last removed
 * whole. A FLUSH removes only for a marked owner. The rows above cannot say that: a request that failed or was
 * answered after the rows were cut may leave a record at the member that no row names. */
struct efs_plock_mark {
    efs_ino_t ino;
    uint64_t owner;
    uint64_t asked; /* g_plock_asked at the owner's latest request */
    uint64_t desc;  /* fi->fh of the open file description of the latest request (K235); 0 once RELEASE took it */
    unsigned busy;  /* requests of the owner not yet returned */
    struct efs_plock_mark *next;
};
static struct efs_plock_mark *g_plock_marks;
static uint64_t g_plock_asked;
static unsigned g_plock_nmarks; /* written under g_plock_mu; read bare: 0 means a FLUSH has nothing to do */

/* The link that holds the mark, or the list's NULL end. g_plock_mu. */
static struct efs_plock_mark **plock_mark_link(efs_ino_t ino, uint64_t owner)
{
    struct efs_plock_mark **link = &g_plock_marks;

    while (*link && ((*link)->ino != ino || (*link)->owner != owner))
        link = &(*link)->next;
    return link;
}

/* Forget the mark unless the owner asked again since `asked` was read. g_plock_mu. */
static void plock_mark_drop(efs_ino_t ino, uint64_t owner, uint64_t asked)
{
    struct efs_plock_mark **link = plock_mark_link(ino, owner), *m = *link;

    if (!m || m->busy || m->asked != asked)
        return;
    *link = m->next;
    free(m);
    __atomic_store_n(&g_plock_nmarks, g_plock_nmarks - 1, __ATOMIC_RELEASE);
}

/* Forget the owner's bytes [start, end) in the rows: a row that reaches outside keeps the parts outside (K227; the
 * member's record is cut the same way). A part that cannot be allocated is not kept: the member still holds it and
 * answers a conflicting request, and the next whole release removes it. g_plock_mu. */
static void plock_rows_drop(efs_ino_t ino, uint64_t owner, off_t start, off_t end)
{
    struct efs_plock **pp = &g_plocks;

    while (*pp) {
        struct efs_plock *p = *pp;
        if (p->ino == ino && p->owner == owner &&
            p->start < end && start < p->end) {
            off_t pend = p->end;
            struct efs_plock *tail = NULL;
            if (end < pend && (tail = calloc(1, sizeof(*tail)))) {
                *tail = *p;
                tail->start = end;
                tail->next = p->next;
                p->next = tail;
            }
            if (p->start < start) {
                p->end = start;
                pp = &(*pp)->next;
                continue;
            }
            *pp = p->next;
            free(p);
            continue;
        }
        pp = &(*pp)->next;
    }
}

/* Forget the owner's rows made up to `seq`, and say whether it has any left. g_plock_mu. */
static int plock_rows_drop_upto(efs_ino_t ino, uint64_t owner, uint64_t seq)
{
    struct efs_plock **pp = &g_plocks;
    int left = 0;

    while (*pp) {
        struct efs_plock *p = *pp;
        if (p->ino == ino && p->owner == owner) {
            if (p->seq <= seq) {
                *pp = p->next;
                free(p);
                continue;
            }
            left = 1;
        }
        pp = &(*pp)->next;
    }
    return left;
}

/* K226, second piece: a release the members did not answer is owed. The retry worker (open.c's pass) sends it again
 * until it is answered, and the owner's next request for a lock on the file waits for it, so a release sent late
 * never removes a lock the owner took after its close. Rows and mark stay until it is answered. */
struct efs_plock_owed {
    efs_ino_t ino;
    uint64_t owner;     /* the FUSE lock owner */
    uint64_t rpc_owner; /* its identity at the members */
    uint64_t asked;     /* the mark's value when the close read it */
    uint64_t seq;       /* rows up to this one are the ones the release is for */
    struct efs_lock_order order; /* what the members are told it covers: the same bytes at every resend */
    struct efs_plock_owed *next;
};
/* Oldest first; a release that fails again goes to the end, so a pass reaches all of them. No cap. */
static struct efs_plock_owed *g_plock_owed, **g_plock_owed_tail = &g_plock_owed;
static unsigned g_plock_nowed; /* written under g_plock_mu; read bare: 0 means nothing is owed */

/* K226: every lock request of the mount draws a number from g_plock_ord (one counter for the mount's life; the
 * owner at the members names the mount start). A grant stores its number in the member's record. A release names
 * what it covers (struct efs_lock_order): its own number, and the F_SETLKW of the same owner and file that were
 * still waiting when it was made, which a later grant must not lose: a request waiting is not a held lock. */
static uint64_t g_plock_ord;
struct efs_plock_wait {
    efs_ino_t ino;
    uint64_t owner;
    uint64_t ord;
    struct efs_open_intr *in; /* NULL: not interruptible; fired: its outcome at the member is not known */
    struct efs_plock_wait *next;
};
static struct efs_plock_wait *g_plock_waits;

/* Client-cache design Part A, pin rule 3: a row with live byte-range lock
 * records is unevictable (a lock owner's later unlock must find the row). */
int efs_client_ino_has_plock(efs_ino_t ino)
{
    int has = 0;

    pthread_mutex_lock(&g_plock_mu);
    for (struct efs_plock *p = g_plocks; p; p = p->next)
        if (p->ino == ino) {
            has = 1;
            break;
        }
    pthread_mutex_unlock(&g_plock_mu);
    return has;
}

static off_t plock_end(const struct flock *fl)
{
    if (fl->l_len == 0)
        return OFF_MAX;
    if (fl->l_start >= 0 && fl->l_len > 0 &&
        fl->l_start > OFF_MAX - fl->l_len)
        return OFF_MAX;
    return fl->l_start + fl->l_len;
}

static int plock_overlap(off_t a0, off_t a1, off_t b0, off_t b1)
{
    return a0 < b1 && b0 < a1;
}

static struct efs_plock *plock_find_conflict(efs_ino_t ino, off_t start,
                                             off_t end, int type,
                                             uint64_t owner)
{
    for (struct efs_plock *p = g_plocks; p; p = p->next) {
        if (p->ino != ino || p->owner == owner ||
            !plock_overlap(p->start, p->end, start, end))
            continue;
        if (p->type == F_WRLCK || type == F_WRLCK)
            return p;
    }
    return NULL;
}

static void plock_range_u64(const struct flock *lock, efs_ino_t ino,
                            uint64_t *start_out, uint64_t *end_out)
{
    off_t start = lock->l_start;
    off_t end;
    off_t base = 0;

    if (lock->l_whence == SEEK_END)
        base = append_end_offset(ino);
    start += base;
    {
        struct flock adj = *lock;
        adj.l_start = start;
        adj.l_whence = SEEK_SET;
        end = plock_end(&adj);
    }

    *start_out = start < 0 ? 0 : (uint64_t)start;
    *end_out = (end < 0 || end == OFF_MAX) ? ~(uint64_t)0 : (uint64_t)end;
}

static uint64_t plock_rpc_owner(struct fuse_file_info *fi)
{
    uint64_t lk = fi ? fi->lock_owner : 0;
    return g_client.flock_token ^ (lk ? lk : 1ull);
}

int efs_fuse_getlk_ino(fuse_ino_t ino, struct fuse_file_info *fi,
                              struct flock *lock)
{
    efs_ino_t inum = efs_file_ino(fi, (efs_ino_t)ino);
    off_t start = lock->l_start;
    off_t end = plock_end(lock);
    struct efs_msg_inode_reply r;
    uint64_t rs, re;
    uint32_t op;
    int rc;

    pthread_mutex_lock(&g_plock_mu);
    struct efs_plock *c = plock_find_conflict(inum, start, end, lock->l_type,
                                              fi ? fi->lock_owner : 0);
    if (c) {
        lock->l_type = c->type;
        lock->l_start = c->start;
        lock->l_len = (c->end == OFF_MAX) ? 0 : (c->end - c->start);
        lock->l_pid = 0;
        pthread_mutex_unlock(&g_plock_mu);
        return 0;
    }
    pthread_mutex_unlock(&g_plock_mu);

    /* Peer locks live on the inode shard, not this client's g_plocks. */
    plock_range_u64(lock, inum, &rs, &re);
    op = EFS_FLOCK_FCNTL | EFS_FLOCK_GETLK;
    op |= (lock->l_type == F_RDLCK) ? EFS_FLOCK_SH : EFS_FLOCK_EX;
    memset(&r, 0, sizeof(r));
    rc = efs_client_rpc_flock_range(g_client.export_id, inum, op,
                                    plock_rpc_owner(fi), rs, re, &r);
    if (rc != EFS_OK)
        return efs_rc_to_errno(rc);
    if (r.inode.nlink == 0)
        lock->l_type = F_UNLCK;
    else {
        lock->l_type = (r.inode.nlink == EFS_FLOCK_SH) ? F_RDLCK : F_WRLCK;
        lock->l_start = (off_t)r.inode.size;
        lock->l_len = (r.inode.ctime == ~(uint64_t)0)
                          ? 0
                          : (off_t)(r.inode.ctime - r.inode.size);
        lock->l_pid = 0;
    }
    return 0;
}

/* The order of a release of the owner's locks on the file, made now. g_plock_mu. */
static void plock_order_release(efs_ino_t ino, uint64_t owner, struct efs_lock_order *o)
{
    memset(o, 0, sizeof(*o));
    o->seq = ++g_plock_ord;
    for (struct efs_plock_wait *w = g_plock_waits; w; w = w->next)
        if (w->ino == ino && w->owner == owner && o->nexc < EFS_LOCK_EXC_MAX && !(w->in && efs_open_intr_fired(w->in)))
            o->exc[o->nexc++] = w->ord;
}

/* K228: libfuse calls this on a thread of its own when the kernel interrupts the F_SETLKW being served: a signal
 * reached the waiting process. The request is cancelled at its member, and a wait on the mount's own table ends. */
static void plock_interrupted(fuse_req_t req, void *data)
{
    (void)req;
    efs_open_intr_fire(data);
    pthread_mutex_lock(&g_plock_mu);
    pthread_cond_broadcast(&g_plock_cv); /* after `fired` is set: a waiter either sees it or is woken here */
    pthread_mutex_unlock(&g_plock_mu);
}

static int plock_grant(efs_ino_t inum, struct fuse_file_info *fi,
                       struct flock *lock, int sleep, uint64_t rs, uint64_t re, struct efs_open_intr *in, uint64_t ord)
{
    struct efs_lock_order order = {.seq = ord};
    uint64_t owner = fi ? fi->lock_owner : 0;
    off_t start = (off_t)rs;
    off_t end = (re == ~(uint64_t)0) ? OFF_MAX : (off_t)re;
    uint32_t op;
    int rc;

    /* F_SETLKW must block in the daemon. Returning EAGAIN here made the
     * kernel fail the syscall at once (fcntl_byte_range_lock: the waiter
     * never acquired after unlock). A non-blocking lock still fails fast. */
    /* The row is made before the member is asked: a failure after its grant would have to be undone, and the only undo
     * is an unlock of the range, which also removes the owner's older lock there. */
    struct efs_plock *n = calloc(1, sizeof(*n));
    if (!n)
        return -ENOMEM;
    for (;;) {
        pthread_mutex_lock(&g_plock_mu);
        while (plock_find_conflict(inum, start, end, lock->l_type, owner)) {
            if (!sleep) {
                pthread_mutex_unlock(&g_plock_mu);
                free(n);
                return -EAGAIN;
            }
            if (in && efs_open_intr_fired(in)) {
                pthread_mutex_unlock(&g_plock_mu);
                free(n);
                return -EINTR;
            }
            pthread_cond_wait(&g_plock_cv, &g_plock_mu);
        }
        pthread_mutex_unlock(&g_plock_mu);

        op = EFS_FLOCK_FCNTL;
        op |= (lock->l_type == F_RDLCK) ? EFS_FLOCK_SH : EFS_FLOCK_EX;
        op |= sleep ? EFS_FLOCK_WAIT : EFS_FLOCK_NB;
        rc = efs_open_lock_call(g_client.export_id, inum, op,
                                        plock_rpc_owner(fi), rs, re, &order, NULL);
        if (rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN) {
            if (!sleep) {
                free(n);
                return -EAGAIN;
            }
            if (in && efs_open_intr_fired(in)) {
                free(n);
                return -EINTR; /* the request ended unsent or cancelled at its member: it took no effect */
            }
            if(efs_client_rpc_past_deadline()){free(n);return efs_rc_to_errno(EFS_ERR_NET);}
            usleep(2000);
            continue;
        }
        if (rc != EFS_OK) {
            free(n);
            return efs_rc_to_errno(rc);
        }

        /* The member granted it: its record is the lock. A row of another owner that is still here belongs to an
         * unlock the member has applied and this mount has not yet noted. */
        pthread_mutex_lock(&g_plock_mu);
        plock_rows_drop(inum, owner, start, end); /* the request replaces the owner's rows over its range */
        n->ino = inum;
        n->owner = owner;
        n->start = start;
        n->end = end;
        n->type = lock->l_type;
        n->seq = ++g_plock_seq;
        n->next = g_plocks;
        g_plocks = n;
        pthread_mutex_unlock(&g_plock_mu);
        return 0;
    }
}

static int plock_owed_settle(efs_ino_t inum, uint64_t owner);

/* A new request of an owner whose release is owed waits for it: sent late, that release would remove the new lock.
 * F_SETLKW waits until the retry worker has it answered (or the request is interrupted); F_SETLK has no wait, and
 * a lock that could not be told from the one being released is ENOLCK, never a conflict that is not there. */
static int plock_owed_has(efs_ino_t inum, uint64_t owner)
{
    for (struct efs_plock_owed *e = g_plock_owed; e; e = e->next)
        if (e->ino == inum && e->owner == owner)
            return 1;
    return 0;
}

static int plock_owed_wait(efs_ino_t inum, uint64_t owner, int sleep, struct efs_open_intr *in)
{
    if (plock_owed_settle(inum, owner) == EFS_OK)
        return 0;
    if (!sleep)
        return -ENOLCK;
    pthread_mutex_lock(&g_plock_mu);
    while (plock_owed_has(inum, owner)) {
        if (in && efs_open_intr_fired(in)) {
            pthread_mutex_unlock(&g_plock_mu);
            return -EINTR;
        }
        pthread_cond_wait(&g_plock_cv, &g_plock_mu);
    }
    pthread_mutex_unlock(&g_plock_mu);
    return 0;
}

/* The request itself: its mark, its number and (F_SETLKW) its place in the ledger of waiting requests. */
static int plock_request(efs_ino_t inum, struct fuse_file_info *fi, struct flock *lock, int sleep,
                         uint64_t rs, uint64_t re, struct efs_open_intr *in)
{
    uint64_t owner = fi ? fi->lock_owner : 0;
    struct efs_plock_wait wait = {.ino = inum, .owner = owner, .in = in};
    struct efs_plock_mark *m;
    unsigned waiting = 0;
    int rc;

    /* Mark before the request: a grant whose answer is lost is held too. */
    pthread_mutex_lock(&g_plock_mu);
    m = *plock_mark_link(inum, owner);
    if (!m) {
        m = calloc(1, sizeof(*m));
        if (!m) {
            pthread_mutex_unlock(&g_plock_mu);
            return -ENOLCK;
        }
        m->ino = inum;
        m->owner = owner;
        m->next = g_plock_marks;
        g_plock_marks = m;
        __atomic_store_n(&g_plock_nmarks, g_plock_nmarks + 1, __ATOMIC_RELEASE);
    }
    if (sleep) {
        for (struct efs_plock_wait *w = g_plock_waits; w; w = w->next)
            waiting += w->ino == inum && w->owner == owner;
        if (waiting >= EFS_LOCK_EXC_MAX) { /* a release names at most this many */
            pthread_mutex_unlock(&g_plock_mu);
            return -ENOLCK;
        }
    }
    m->asked = ++g_plock_asked;
    m->desc = fi ? fi->fh : 0;
    m->busy++;
    wait.ord = ++g_plock_ord;
    if (sleep) {
        wait.next = g_plock_waits;
        g_plock_waits = &wait;
    }
    pthread_mutex_unlock(&g_plock_mu);
    rc = plock_grant(inum, fi, lock, sleep, rs, re, in, wait.ord);
    pthread_mutex_lock(&g_plock_mu);
    if (sleep)
        for (struct efs_plock_wait **pp = &g_plock_waits; *pp; pp = &(*pp)->next)
            if (*pp == &wait) {
                *pp = wait.next;
                break;
            }
    m->busy--; /* a busy mark is never freed */
    pthread_mutex_unlock(&g_plock_mu);
    return rc;
}

int efs_fuse_setlk_ino(fuse_ino_t ino, struct fuse_file_info *fi,
                              struct flock *lock, int sleep)
{
    efs_ino_t inum = efs_file_ino(fi, (efs_ino_t)ino);
    uint64_t owner = fi ? fi->lock_owner : 0;
    struct efs_plock_mark *m;
    uint64_t rs, re, asked;
    off_t start, end;
    uint32_t op;
    int rc;

    plock_range_u64(lock, inum, &rs, &re);
    start = (off_t)rs;
    end = (re == ~(uint64_t)0) ? OFF_MAX : (off_t)re;
    if (lock->l_type == F_UNLCK) {
        pthread_mutex_lock(&g_plock_mu);
        m = *plock_mark_link(inum, owner);
        asked = m ? m->asked : 0;
        struct efs_lock_order uo;
        plock_order_release(inum, owner, &uo);
        pthread_mutex_unlock(&g_plock_mu);
        op = EFS_FLOCK_UN | EFS_FLOCK_FCNTL;
        rc = efs_open_lock_call(g_client.export_id, inum, op,
                                        plock_rpc_owner(fi), rs, re, &uo, NULL);
        pthread_mutex_lock(&g_plock_mu);
        if (rc == EFS_OK) /* a failed unlock may not have been applied: the rows stay, and the release at close() names them */
            plock_rows_drop(inum, owner, start, end);
        if (rc == EFS_OK && !rs && re == ~(uint64_t)0)
            plock_mark_drop(inum, owner, asked);
        /* Blocking setlk waits on this cond instead of returning EAGAIN.
         * Wake it only after the server release has been applied, so the
         * waiter's follow-up GRANT does not see the lock we just dropped. */
        pthread_cond_broadcast(&g_plock_cv);
        pthread_mutex_unlock(&g_plock_mu);
        return efs_rc_to_errno(rc);
    }

    struct efs_open_intr intr;
    int armed = sleep && t_req;
    if (armed) {
        efs_open_intr_init(&intr);
        efs_open_intr_set(&intr);
        fuse_req_interrupt_func(t_req, plock_interrupted, &intr); /* an interrupt already sent calls it at once */
    }
    rc = plock_owed_wait(inum, owner, sleep, armed ? &intr : NULL);
    if (!rc)
        rc = plock_request(inum, fi, lock, sleep, rs, re, armed ? &intr : NULL);
    if (armed) {
        fuse_req_interrupt_func(t_req, NULL, NULL); /* waits out a running callback */
        efs_open_intr_set(NULL);
        pthread_mutex_destroy(&intr.mu);
    }
    return rc;
}

static int plock_owner_asking(efs_ino_t ino, uint64_t owner)
{
    pthread_mutex_lock(&g_plock_mu);
    struct efs_plock_mark *m = *plock_mark_link(ino, owner);
    int asking = m && m->busy;
    pthread_mutex_unlock(&g_plock_mu);
    return asking;
}

/* One release of the owner's record locks on the file, numbered `ord`, for the rows made up to `snap`: the whole file at
 * once; a full identity window is waited for when `wait`. While another thread of the owner has a request in flight
 * the whole file is refused (its range is part of it): then each held range is released by itself, once. *parts says
 * so. The release has a deadline of its own and gives the caller's back. A mount that no longer holds the file (STALE,
 * NOT_FOUND) has nothing to release: the members drop a file's records at its last close. */
static int plock_call(int owed, efs_ino_t inum, uint32_t op, uint64_t rpc_owner, uint64_t start, uint64_t end,
                      const struct efs_lock_order *ord)
{
    /* A release that is owed is sent after the descriptors are gone: the mount holds no open row of the file then,
     * and efs_open_lock_call would answer STALE without asking anyone. */
    return owed ? efs_client_rpc_flock_ordered(g_client.export_id, inum, op, rpc_owner, start, end, ord, NULL)
                : efs_open_lock_call(g_client.export_id, inum, op, rpc_owner, start, end, ord, NULL);
}

static int plock_release(efs_ino_t inum, uint64_t owner, uint64_t rpc_owner, uint64_t snap,
                         const struct efs_lock_order *ord, int wait, int owed, int *parts)
{
    uint64_t held[EFS_LOCK_CAP][2];
    unsigned n = 0;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = stats_now_ms() + EFS_IO_TIMEOUT_MS;
    if (previous && previous < deadline)
        deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    const uint32_t op = EFS_FLOCK_UN | EFS_FLOCK_FCNTL;
    int rc;
    *parts = 0;
    for (;;) {
        uint64_t sig = efs_client_opid_sig(); /* before the attempt, as in efs_fuse_flock_ino */
        rc = plock_call(owed, inum, op, rpc_owner, 0, ~(uint64_t)0, ord);
        if (rc != EFS_ERR_BUSY)
            break;
        *parts = plock_owner_asking(inum, owner);
        uint64_t now = stats_now_ms();
        if (*parts || !wait || now >= deadline)
            break;
        efs_client_opid_wait_changed(sig, (unsigned)(deadline - now));
    }
    if (*parts) {
        pthread_mutex_lock(&g_plock_mu);
        int more = 0;
        for (struct efs_plock *p = g_plocks; p; p = p->next)
            if (p->ino == inum && p->owner == owner && p->seq <= snap) {
                if (n == EFS_LOCK_CAP) {
                    more = 1; /* more held ranges than the array: not all can be named, the release is owed */
                    break;
                }
                held[n][0] = (uint64_t)p->start;
                held[n][1] = p->end == OFF_MAX ? ~(uint64_t)0 : (uint64_t)p->end;
                n++;
            }
        pthread_mutex_unlock(&g_plock_mu);
        rc = more ? EFS_ERR_BUSY : EFS_OK;
        for (unsigned i = 0; i < n; i++) {
            int one = plock_call(owed, inum, op, rpc_owner, held[i][0], held[i][1], ord);
            if (one != EFS_OK && one != EFS_ERR_STALE && one != EFS_ERR_NOT_FOUND)
                rc = one;
        }
    }
    efs_client_rpc_set_deadline_ms(previous);
    return rc == EFS_ERR_STALE || rc == EFS_ERR_NOT_FOUND ? EFS_OK : rc;
}

/* The release numbered `ord` was answered: the rows it was for go, the mark with them unless the owner asked again,
 * has a request in flight (its mark is busy) or took a lock since (a grant that came in during the release is held
 * and has a row of a later number). An owed entry goes only if it is this release or an older one: a later close
 * may have replaced its numbers while this copy was on its way. The waiters on the mount's table are woken after the
 * members applied it. g_plock_mu. */
static void plock_released(efs_ino_t inum, uint64_t owner, uint64_t asked, uint64_t snap, uint64_t ord)
{
    int left = plock_rows_drop_upto(inum, owner, snap);
    if (!left)
        plock_mark_drop(inum, owner, asked);
    struct efs_plock_owed **pp = &g_plock_owed;
    while (*pp && ((*pp)->ino != inum || (*pp)->owner != owner))
        pp = &(*pp)->next;
    if (*pp && (*pp)->order.seq <= ord) {
        struct efs_plock_owed *e = *pp;
        if (g_plock_owed_tail == &e->next)
            g_plock_owed_tail = pp;
        *pp = e->next;
        free(e);
        __atomic_store_n(&g_plock_nowed, g_plock_nowed - 1, __ATOMIC_RELEASE);
        fprintf(stderr, "flush-lock ino=%llu: owed release answered\n", (unsigned long long)inum);
    }
    pthread_cond_broadcast(&g_plock_cv);
}

/* The release was not answered: it is owed (one entry per owner and file; a later close replaces its numbers). A
 * new entry goes to the end. 0 when there is no memory for it: the caller says so. g_plock_mu. */
static int plock_owe(efs_ino_t inum, uint64_t owner, uint64_t rpc_owner, uint64_t asked, uint64_t snap,
                     const struct efs_lock_order *ord)
{
    struct efs_plock_owed *e = g_plock_owed;
    while (e && (e->ino != inum || e->owner != owner))
        e = e->next;
    if (!e) {
        if (!(e = calloc(1, sizeof(*e))))
            return 0;
        e->ino = inum;
        e->owner = owner;
        *g_plock_owed_tail = e;
        g_plock_owed_tail = &e->next;
        __atomic_store_n(&g_plock_nowed, g_plock_nowed + 1, __ATOMIC_RELEASE);
    }
    e->rpc_owner = rpc_owner;
    e->asked = asked;
    e->seq = snap;
    e->order = *ord;
    return 1;
}

/* Send an owed release again, once, without waiting for a window. */
static int plock_owed_try(const struct efs_plock_owed *e)
{
    int parts, rc = plock_release(e->ino, e->owner, e->rpc_owner, e->seq, &e->order, 0, 1, &parts);

    if (rc == EFS_OK) {
        pthread_mutex_lock(&g_plock_mu);
        plock_released(e->ino, e->owner, e->asked, e->seq, e->order.seq);
        pthread_mutex_unlock(&g_plock_mu);
    }
    return rc;
}

unsigned efs_fuse_plock_owed_count(void)
{
    return __atomic_load_n(&g_plock_nowed, __ATOMIC_ACQUIRE);
}

/* The retry worker's visit (open.c, every pass). Sends nothing when nothing is owed. Each pass tries the oldest
 * PLOCK_OWED_PASS entries (one RPC each, at most); one that is not answered goes to the end, so no entry waits on
 * others that keep failing. BUSY while something is still owed. */
#define PLOCK_OWED_PASS 16
int efs_fuse_plock_owed_pass(void)
{
    struct efs_plock_owed todo[PLOCK_OWED_PASS];
    unsigned n = 0;

    if (!__atomic_load_n(&g_plock_nowed, __ATOMIC_ACQUIRE))
        return EFS_OK;
    pthread_mutex_lock(&g_plock_mu);
    for (struct efs_plock_owed *e = g_plock_owed; e && n < PLOCK_OWED_PASS; e = e->next) {
        todo[n] = *e;
        todo[n++].next = NULL;
    }
    pthread_mutex_unlock(&g_plock_mu);
    for (unsigned i = 0; i < n; i++) {
        if (plock_owed_try(&todo[i]) == EFS_OK)
            continue;
        pthread_mutex_lock(&g_plock_mu); /* not answered: behind the others */
        struct efs_plock_owed **pp = &g_plock_owed;
        while (*pp && ((*pp)->ino != todo[i].ino || (*pp)->owner != todo[i].owner))
            pp = &(*pp)->next;
        if (*pp && (*pp)->next) {
            struct efs_plock_owed *e = *pp;
            *pp = e->next;
            e->next = NULL;
            *g_plock_owed_tail = e;
            g_plock_owed_tail = &e->next;
        }
        pthread_mutex_unlock(&g_plock_mu);
    }
    return __atomic_load_n(&g_plock_nowed, __ATOMIC_ACQUIRE) ? EFS_ERR_BUSY : EFS_OK;
}

/* Send the owner's owed release now (a new request of the owner waits for it). */
static int plock_owed_settle(efs_ino_t inum, uint64_t owner)
{
    struct efs_plock_owed copy;
    int found = 0;

    if (!__atomic_load_n(&g_plock_nowed, __ATOMIC_ACQUIRE))
        return EFS_OK;
    pthread_mutex_lock(&g_plock_mu);
    for (struct efs_plock_owed *e = g_plock_owed; e; e = e->next)
        if (e->ino == inum && e->owner == owner) {
            copy = *e;
            found = 1;
            break;
        }
    pthread_mutex_unlock(&g_plock_mu);
    return found ? plock_owed_try(&copy) : EFS_OK;
}

/* K226: FLUSH. The kernel sends one for every close() of a descriptor, in exit and kill too, with the closing
 * process's lock owner: POSIX removes all of that process's record locks on the file there. flock() locks belong to
 * the open file description and wait for RELEASE. A release no member answered is owed and sent again by the retry
 * worker: the rows stay, the inode stays pinned, and the owner's next lock request waits for it. -EIO when it could not
 * even be owed (no memory): the close() reports it. */
static int plock_flush_owner(efs_ino_t inum, uint64_t owner)
{
    uint64_t rpc_owner = g_client.flock_token ^ (owner ? owner : 1ull), asked, snap;
    struct efs_lock_order ord;
    int parts, owed = 0;

    pthread_mutex_lock(&g_plock_mu);
    struct efs_plock_mark *m = *plock_mark_link(inum, owner);
    if (!m) {
        pthread_mutex_unlock(&g_plock_mu);
        return 0;
    }
    asked = m->asked;
    snap = g_plock_seq;
    plock_order_release(inum, owner, &ord);
    pthread_mutex_unlock(&g_plock_mu);

    int rc = plock_release(inum, owner, rpc_owner, snap, &ord, 1, 0, &parts);
    pthread_mutex_lock(&g_plock_mu);
    if (rc == EFS_OK)
        plock_released(inum, owner, asked, snap, ord.seq);
    else
        owed = plock_owe(inum, owner, rpc_owner, asked, snap, &ord);
    pthread_mutex_unlock(&g_plock_mu);
    if (rc != EFS_OK)
        fprintf(stderr, "flush-lock ino=%llu rc=%d: record locks of a closed descriptor %s\n",
                (unsigned long long)inum, rc, owed ? "are owed, sent again until answered" : "may stay held (no memory to owe them)");
    return rc == EFS_OK || owed ? 0 : -EIO;
}

int efs_fuse_plock_flush(fuse_ino_t ino, struct fuse_file_info *fi)
{
    if (!fi || !__atomic_load_n(&g_plock_nmarks, __ATOMIC_ACQUIRE))
        return 0;
    return plock_flush_owner(efs_file_ino(fi, (efs_ino_t)ino), fi->lock_owner);
}

/* K235: RELEASE, once per open file description when its last descriptor is closed. An open file description lock
 * (F_OFD_SETLK) is owned by the description: its owner is not the closing process's, so the FLUSH above never finds
 * it, and the kernel skips the unlock at the close of an open file description lock (fuse_setlk: "handled by flush").
 * Every owner whose latest request came through this description is released now. A process's own (classic) locks of the
 * description were released by the FLUSH of the same close, or are owed; a later classic request of that process went
 * through another description or its mark names it, so it is not taken here. */
void efs_fuse_plock_release_desc(fuse_ino_t ino, struct fuse_file_info *fi)
{
    if (!fi || !__atomic_load_n(&g_plock_nmarks, __ATOMIC_ACQUIRE))
        return;
    efs_ino_t inum = efs_file_ino(fi, (efs_ino_t)ino);
    for (;;) {
        uint64_t owner = 0;
        int found = 0;
        pthread_mutex_lock(&g_plock_mu);
        for (struct efs_plock_mark *m = g_plock_marks; m; m = m->next)
            if (m->ino == inum && m->desc == fi->fh && fi->fh) {
                m->desc = 0; /* taken: once */
                owner = m->owner;
                found = 1;
                break;
            }
        pthread_mutex_unlock(&g_plock_mu);
        if (!found)
            return;
        (void)plock_flush_owner(inum, owner);
    }
}

int efs_fuse_flock_ino(fuse_ino_t ino, struct fuse_file_info *fi, int op)
{
    efs_ino_t fh = efs_file_ino(fi, (efs_ino_t)ino);
    if (!fi) return -EBADF;
    uint64_t owner = g_client.flock_token ^ fi->lock_owner;
    uint32_t rpc_op = (uint32_t)op;
    if (!(op & (LOCK_UN | LOCK_NB))) rpc_op |= EFS_FLOCK_WAIT;
    int rc;
    if (getenv("EFS_FLOCK_DBG"))
        fprintf(stderr, "flock: ino=%llu op=%u owner=%llu\n",
                (unsigned long long)fh, op, (unsigned long long)owner);
    /* K21: a NB or UN request refused because the identity window is full, or because a release of another
     * description is still in flight, is not contention: it waits for an identity to end and asks again (7 mounts at
     * once made flock(LOCK_EX|LOCK_NB) answer EAGAIN on a free lock). Any other BUSY (a request of this same owner in
     * flight) is the answer at once, as is every BUSY of a blocking request. The wait is the 30 s a namespace
     * callback has (ll_run.c), or the caller's own deadline when it is sooner; it sets no rpc deadline, so the
     * inode stripe keeps its plain lock. Not interruptible: FUSE INTERRUPT is not looked at while it waits. */
    uint64_t previous=efs_client_rpc_deadline_ms();
    int windowed=!(rpc_op&EFS_FLOCK_WAIT);
    const uint64_t admission_ms=30000; /* the budget a namespace callback has (ll_run.c) */
    uint64_t limit=stats_now_ms()+admission_ms;
    if(previous && previous<limit)limit=previous;
    for(;;) {
        uint64_t sig=efs_client_opid_sig(); /* before the attempt: an identity ending during it is not missed */
        (void)efs_client_busy_retry_take();
        rc=efs_open_flock_call(fh,rpc_op,owner,efs_file_handle(fi));
        if(rc!=EFS_ERR_BUSY || !windowed || !efs_client_busy_retry_take())break;
        uint64_t now=stats_now_ms();
        if(now>=limit)break;
        efs_client_opid_wait_changed(sig,(unsigned)(limit-now));
    }
    if (rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN)
        return -EAGAIN;
    return efs_rc_to_errno(rc);
}

/* Parent of a daemonized efs-fuse waits on this until FUSE_INIT has run.
 * fuse_mount() puts the path in /proc/mounts before fuse_loop_mt is reading,
 * so a parent that returned at fuse_daemonize advertised a mount that could
 * not yet serve. -1 when running foreground. */
int g_fuse_ready_wr = -1;

static void efs_fuse_note_serving(void)
{
    int fd = g_fuse_ready_wr;
    if (fd >= 0) {
        g_fuse_ready_wr = -1;
        char c = 'R';
        ssize_t written;
        do { written = write(fd, &c, 1); }
        while (written < 0 && errno == EINTR);
        if (written != 1)
            fprintf(stderr, "fuse readiness notification failed: %s\n",
                    written < 0 ? strerror(errno) : "short write");
        close(fd);
    }
    fprintf(stderr, "fuse serving\n");
    fflush(stderr);
}

int efs_fuse_wait_ready(int rfd, pid_t child, int timeout_ms)
{
    struct pollfd p = { .fd = rfd, .events = POLLIN };
    while (timeout_ms > 0) {
        int slice = timeout_ms > 200 ? 200 : timeout_ms;
        int pr = poll(&p, 1, slice);
        if (pr < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (pr > 0) {
            char c = 0;
            ssize_t n = read(rfd, &c, 1);
            return (n == 1 && c == 'R') ? 0 : -1;
        }
        int st = 0;
        if (waitpid(child, &st, WNOHANG) == child)
            return -1;
        timeout_ms -= slice;
    }
    kill(child, SIGTERM);
    usleep(200000);
    kill(child, SIGKILL);
    waitpid(child, NULL, 0);
    return -1;
}

void efs_fuse_init(void *userdata, struct fuse_conn_info *conn)
{
    (void)userdata;
    efs_dcache_init();
    efs_open_set_retry_hook(efs_fuse_plock_owed_pass);
    efs_open_retry_start();
    (void)efs_client_view_start();
    /* Timeouts are per lookup/getattr reply (always 0). There is no
     * fuse_config on the low-level API. */
    if (conn) {
        /* libfuse requires this to match the max_read mount option. */
        conn->max_read = 512u << 10;
        uint32_t cs = fuse_chunk_size();
        uint32_t want = (uint32_t)EFS_WRITE_PIPELINE * cs;
        if (want < (1u << 20))
            want = (1u << 20);
        if (want > (16u << 20))
            want = (16u << 20);
        if (conn->max_write == 0 || conn->max_write > want)
            conn->max_write = want;
        if (conn->max_readahead == 0 || conn->max_readahead > (16u << 20))
            conn->max_readahead = 16u << 20;
        if (conn->max_background < 128)
            conn->max_background = 128;
#ifdef FUSE_CAP_ASYNC_READ
        if (conn->capable & FUSE_CAP_ASYNC_READ)
            conn->want |= FUSE_CAP_ASYNC_READ;
#endif
#ifdef FUSE_CAP_PARALLEL_DIROPS
        if (conn->capable & FUSE_CAP_PARALLEL_DIROPS)
            conn->want |= FUSE_CAP_PARALLEL_DIROPS;
#endif
#ifdef FUSE_CAP_POSIX_LOCKS
        if (conn->capable & FUSE_CAP_POSIX_LOCKS)
            conn->want |= FUSE_CAP_POSIX_LOCKS;
#endif
#ifdef FUSE_CAP_FLOCK_LOCKS
        if (conn->capable & FUSE_CAP_FLOCK_LOCKS)
            conn->want |= FUSE_CAP_FLOCK_LOCKS;
#endif
#ifdef FUSE_CAP_ATOMIC_O_TRUNC
        /* K207: with the truncation inside OPEN, the kernel lets write() run during it and the cut bytes come back.
         * Declined, open(O_TRUNC) sends a size SETATTR under the inode lock, which holds write() off as for
         * ftruncate(). libfuse asks by default, so clear it. */
        conn->want &= ~FUSE_CAP_ATOMIC_O_TRUNC;
#endif
#ifdef FUSE_CAP_ASYNC_DIO
        if (conn->capable & FUSE_CAP_ASYNC_DIO)
            conn->want |= FUSE_CAP_ASYNC_DIO;
#endif
#ifdef FUSE_CAP_HANDLE_KILLPRIV
        /* Entry points remove privileges explicitly. libfuse 3.16 does
         * not forward HANDLE_KILLPRIV in INIT; kernel MODE|SIZE removal is
         * deferred to the authorized SIZE path, never treated as chmod. */
        conn->want &= ~FUSE_CAP_HANDLE_KILLPRIV;
#endif
#ifdef FUSE_CAP_HANDLE_KILLPRIV_V2
        conn->want &= ~FUSE_CAP_HANDLE_KILLPRIV_V2;
#endif
#ifdef FUSE_CAP_WRITEBACK_CACHE
        /* Direct-I/O is the coherence contract; do not let libfuse turn
         * kernel writeback back on. */
        conn->want &= ~FUSE_CAP_WRITEBACK_CACHE;
#endif
#ifdef FUSE_CAP_SPLICE_READ
        /* Off, with no switch (D42). W15.5 asked for splice reads (Sep 29)
         * and the first profile with it (fstor007 ecopy) showed no gain:
         * libfuse splices /dev/fuse into a pipe and the write handler's
         * fuse_buf_copy then read()s the pipe into the dcache buffer, the
         * same kernel->user copy read(/dev/fuse) does, plus one splice per
         * request (24 668 in 67 s, 17 072 of them header-sized). */
        conn->want &= ~FUSE_CAP_SPLICE_READ;
#endif
#ifdef FUSE_CAP_EXPORT_SUPPORT
        /* No NFS re-export (D42, W152 out of alpha): the kernel never
         * builds file handles for an efs mount. */
        conn->want &= ~FUSE_CAP_EXPORT_SUPPORT;
#endif
        if (conn->congestion_threshold < 96)
            conn->congestion_threshold = 96;
    }
    efs_client_stage_set_pin_hooks(efs_client_ino_is_open,
                                   efs_client_ino_has_plock);
    efs_client_enable_meta_batch(4096);
    efs_fuse_note_serving();
}
