/*
 * HOST TEST DOUBLE - NOT QNX. See host/include/sys/neutrino.h.
 *
 * Local channels (ChannelCreate/ConnectAttach) rendezvous in-process.
 * Named channels (name_attach/name_open) use unix-domain stream sockets under
 * $LL_MOCK_DIR (default /tmp/ll_mock_<uid>) so separate processes can talk,
 * be killed and be restarted exactly like separate QNX processes.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

#include <sys/dispatch.h>
#include <sys/neutrino.h>

#define MAXCH 64
#define MAXRCV 8192
#define LOCAL_COID_BASE 100000
#define REMOTE_COID_BASE 200000
#define MAXREMOTE 256

typedef struct ev {
    int kind;                 /* 0 message, 1 pulse */
    int rcvid;
    struct _pulse pulse;
    char *buf;
    size_t len;
    struct ev *next;
} ev_t;

typedef struct rv {            /* rendezvous for an in-process MsgSend */
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int done, abandoned, status, err;
    void *rbuf;
    size_t rcap, got;
} rv_t;

typedef struct { int used, remote, fd; rv_t *rv; } rcv_t;

typedef struct {
    int used;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    ev_t *head, *tail;
    int listen_fd;
    char path[256];
} chan_t;

static chan_t g_ch[MAXCH];
static rcv_t g_rcv[MAXRCV];
static int g_rcv_next = 1;
static int g_remote_fd[MAXREMOTE];
static int g_remote_used[MAXREMOTE];
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t g_remote_io_mu = PTHREAD_MUTEX_INITIALIZER;
static __thread uint64_t t_timeout_ns;
static pthread_once_t g_once = PTHREAD_ONCE_INIT;

static void init_once(void)
{
    signal(SIGPIPE, SIG_IGN);
}

static const char *sock_dir(void)
{
    static char d[200];
    const char *e = getenv("LL_MOCK_DIR");
    if (e && *e) return e;
    snprintf(d, sizeof d, "/tmp/ll_mock_%d", (int)getuid());
    return d;
}

static void sock_path(const char *name, char *out, size_t n)
{
    char safe[80];
    size_t i;
    for (i = 0; name[i] && i < sizeof safe - 1; i++) safe[i] = (name[i] == '/') ? '_' : name[i];
    safe[i] = 0;
    snprintf(out, n, "%s/%s.sock", sock_dir(), safe);
}

static void push(chan_t *c, ev_t *e)
{
    e->next = NULL;
    pthread_mutex_lock(&c->mu);
    if (c->tail) c->tail->next = e; else c->head = e;
    c->tail = e;
    pthread_cond_signal(&c->cv);
    pthread_mutex_unlock(&c->mu);
}

static int rcv_alloc(int remote, int fd, rv_t *rv)
{
    int id;
    pthread_mutex_lock(&g_mu);
    do {
        id = g_rcv_next++;
        if (g_rcv_next >= MAXRCV) g_rcv_next = 1;
    } while (g_rcv[id].used);
    g_rcv[id] = (rcv_t){ 1, remote, fd, rv };
    pthread_mutex_unlock(&g_mu);
    return id;
}

/* ------------------------------------------------------------ channels */
int ChannelCreate(unsigned flags)
{
    int i;
    (void)flags;
    pthread_once(&g_once, init_once);
    pthread_mutex_lock(&g_mu);
    for (i = 1; i < MAXCH; i++)
        if (!g_ch[i].used) {
            memset(&g_ch[i], 0, sizeof g_ch[i]);
            g_ch[i].used = 1;
            g_ch[i].listen_fd = -1;
            pthread_mutex_init(&g_ch[i].mu, NULL);
            pthread_cond_init(&g_ch[i].cv, NULL);
            pthread_mutex_unlock(&g_mu);
            return i;
        }
    pthread_mutex_unlock(&g_mu);
    errno = EAGAIN;
    return -1;
}

int ChannelDestroy(int chid)
{
    if (chid > 0 && chid < MAXCH) g_ch[chid].used = 0;
    return 0;
}

int ConnectAttach(uint32_t nd, pid_t pid, int chid, unsigned index, int flags)
{
    (void)nd; (void)pid; (void)index; (void)flags;
    if (chid <= 0 || chid >= MAXCH || !g_ch[chid].used) { errno = ESRCH; return -1; }
    return LOCAL_COID_BASE + chid;
}

int ConnectDetach(int coid) { (void)coid; return 0; }

int TimerTimeout(clockid_t id, int flags, const struct sigevent *notify, const uint64_t *ntime, uint64_t *otime)
{
    struct timespec ts;
    uint64_t now;
    (void)id; (void)flags; (void)notify; (void)otime;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    now = (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
    /* Model QNX semantics: ntime is an ABSOLUTE CLOCK_MONOTONIC deadline. */
    t_timeout_ns = ntime ? (*ntime > now ? *ntime - now : 1ull) : 0;
    return 0;
}

/* ------------------------------------------------------------- framing */
static int wr_all(int fd, const void *p, size_t n)
{
    const char *c = p;
    while (n) {
        ssize_t w = send(fd, c, n, MSG_NOSIGNAL);
        if (w <= 0) { if (w < 0 && errno == EINTR) continue; return -1; }
        c += w;
        n -= (size_t)w;
    }
    return 0;
}

static void set_send_timeout(int fd)
{
    struct timeval tv = { 1, 0 };
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
}

static int rd_all(int fd, void *p, size_t n, int timeout_ms)
{
    char *c = p;
    while (n) {
        ssize_t r;
        if (timeout_ms >= 0) {
            struct pollfd pf = { fd, POLLIN, 0 };
            int pr = poll(&pf, 1, timeout_ms);
            if (pr == 0) { errno = ETIMEDOUT; return -2; }
            if (pr < 0) { if (errno == EINTR) continue; return -1; }
        }
        r = recv(fd, c, n, 0);
        if (r <= 0) { if (r < 0 && errno == EINTR) continue; return -1; }
        c += r;
        n -= (size_t)r;
    }
    return 0;
}

typedef struct { uint32_t kind, len; int32_t code, value; } req_hdr_t;     /* kind 0 msg, 1 pulse */
typedef struct { int32_t status, err; uint32_t len; } rep_hdr_t;

/* ------------------------------------------------------ server plumbing */
typedef struct { int chid, fd; } conn_arg_t;

static void *conn_thread(void *a)
{
    conn_arg_t ca = *(conn_arg_t *)a;
    chan_t *c = &g_ch[ca.chid];
    free(a);
    for (;;) {
        req_hdr_t h;
        ev_t *e;
        if (rd_all(ca.fd, &h, sizeof h, -1) != 0) break;
        e = calloc(1, sizeof *e);
        if (h.kind == 0) {
            e->kind = 0;
            e->len = h.len;
            e->buf = malloc(h.len + 1);
            if (h.len && rd_all(ca.fd, e->buf, h.len, -1) != 0) { free(e->buf); free(e); break; }
            e->rcvid = rcv_alloc(1, ca.fd, NULL);
        } else {
            e->kind = 1;
            e->pulse.code = (int8_t)h.code;
            e->pulse.value.sival_int = h.value;
            e->pulse.scoid = ca.fd;
        }
        push(c, e);
    }
    {
        ev_t *e = calloc(1, sizeof *e);
        e->kind = 1;
        e->pulse.code = _PULSE_CODE_DISCONNECT;
        e->pulse.scoid = ca.fd;
        push(c, e);
    }
    close(ca.fd);
    return NULL;
}

static void *accept_thread(void *a)
{
    int chid = (int)(intptr_t)a;
    chan_t *c = &g_ch[chid];
    for (;;) {
        int fd = accept(c->listen_fd, NULL, NULL);
        pthread_t t;
        conn_arg_t *ca;
        if (fd < 0) { if (errno == EINTR) continue; break; }
        /* A stopped client must not wedge a server in MsgReply forever. */
        set_send_timeout(fd);
        ca = malloc(sizeof *ca);
        ca->chid = chid;
        ca->fd = fd;
        pthread_create(&t, NULL, conn_thread, ca);
        pthread_detach(t);
    }
    return NULL;
}

name_attach_t *name_attach(dispatch_t *dpp, const char *path, unsigned flags)
{
    char sp[300];
    struct sockaddr_un a;
    int chid, probe;
    pthread_t t;
    name_attach_t *na;
    (void)dpp; (void)flags;

    pthread_once(&g_once, init_once);
    mkdir(sock_dir(), 0777);
    sock_path(path, sp, sizeof sp);
    probe = socket(AF_UNIX, SOCK_STREAM, 0);
    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
    snprintf(a.sun_path, sizeof a.sun_path, "%.*s", (int)sizeof a.sun_path - 1, sp);
    if (connect(probe, (struct sockaddr *)&a, sizeof a) == 0) { close(probe); errno = EEXIST; return NULL; }
    close(probe);
    unlink(sp);

    chid = ChannelCreate(0);
    if (chid < 0) return NULL;
    g_ch[chid].listen_fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (bind(g_ch[chid].listen_fd, (struct sockaddr *)&a, sizeof a) != 0 || listen(g_ch[chid].listen_fd, 16) != 0)
        return NULL;
    snprintf(g_ch[chid].path, sizeof g_ch[chid].path, "%.*s", (int)sizeof g_ch[chid].path - 1, sp);
    pthread_create(&t, NULL, accept_thread, (void *)(intptr_t)chid);
    pthread_detach(t);
    na = calloc(1, sizeof *na);
    na->chid = chid;
    return na;
}

int name_detach(name_attach_t *attach, unsigned flags)
{
    (void)flags;
    if (!attach) return -1;
    close(g_ch[attach->chid].listen_fd);
    unlink(g_ch[attach->chid].path);
    free(attach);
    return 0;
}

int name_open(const char *name, int flags)
{
    char sp[300];
    struct sockaddr_un a;
    int fd, i;
    (void)flags;
    pthread_once(&g_once, init_once);
    sock_path(name, sp, sizeof sp);
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
        snprintf(a.sun_path, sizeof a.sun_path, "%.*s", (int)sizeof a.sun_path - 1, sp);
    {
   /* A wedged server must not block the client forever: real QNX name_open
         * plus the caller's TimerTimeout would bound this. Model that bound. */
        int fl = fcntl(fd, F_GETFL, 0);
        struct pollfd pf = { fd, POLLOUT, 0 };
        int cr;
        fcntl(fd, F_SETFL, fl | O_NONBLOCK);
        cr = connect(fd, (struct sockaddr *)&a, sizeof a);
        if (cr != 0 && errno == EINPROGRESS) {
            if (poll(&pf, 1, 250) == 1) {
                int soerr = 0; socklen_t sl = sizeof soerr;
                getsockopt(fd, SOL_SOCKET, SO_ERROR, &soerr, &sl);
                if (soerr == 0) cr = 0; else errno = soerr;
            } else {
                errno = ETIMEDOUT;
            }
        }
        fcntl(fd, F_SETFL, fl);
        if (cr != 0) { close(fd); errno = ENOENT; return -1; }
        set_send_timeout(fd);
    }
    pthread_mutex_lock(&g_mu);
    for (i = 0; i < MAXREMOTE; i++)
        if (!g_remote_used[i]) {
            g_remote_used[i] = 1;
            g_remote_fd[i] = fd;
            pthread_mutex_unlock(&g_mu);
            return REMOTE_COID_BASE + i;
        }
    pthread_mutex_unlock(&g_mu);
    close(fd);
    errno = EMFILE;
    return -1;
}

int name_close(int coid)
{
    int i = coid - REMOTE_COID_BASE;
    if (i < 0 || i >= MAXREMOTE) return -1;
    pthread_mutex_lock(&g_mu);
    if (g_remote_used[i]) { close(g_remote_fd[i]); g_remote_used[i] = 0; }
    pthread_mutex_unlock(&g_mu);
    return 0;
}

static int remote_fd(int coid)
{
    int i = coid - REMOTE_COID_BASE, fd = -1;
    if (i < 0 || i >= MAXREMOTE) return -1;
    pthread_mutex_lock(&g_mu);
    if (g_remote_used[i]) fd = g_remote_fd[i];
    pthread_mutex_unlock(&g_mu);
    return fd;
}

/* ------------------------------------------------------------ messaging */
int MsgReceive(int chid, void *msg, int bytes, struct _msg_info *info)
{
    chan_t *c;
    ev_t *e;
    int rc;
    if (chid <= 0 || chid >= MAXCH || !g_ch[chid].used) { errno = EBADF; return -1; }
    c = &g_ch[chid];
    pthread_mutex_lock(&c->mu);
    while (!c->head) pthread_cond_wait(&c->cv, &c->mu);
    e = c->head;
    c->head = e->next;
    if (!c->head) c->tail = NULL;
    pthread_mutex_unlock(&c->mu);
    if (info) memset(info, 0, sizeof *info);
    if (e->kind == 1) {
        size_t n = sizeof e->pulse < (size_t)bytes ? sizeof e->pulse : (size_t)bytes;
        memcpy(msg, &e->pulse, n);
        rc = 0;
    } else {
        size_t n = e->len < (size_t)bytes ? e->len : (size_t)bytes;
        memcpy(msg, e->buf, n);
        rc = e->rcvid;
        if (info) info->msglen = (int32_t)n, info->srcmsglen = (int32_t)e->len;
        free(e->buf);
    }
    free(e);
    return rc;
}

static int reply_common(int rcvid, int status, int err, const void *msg, int bytes)
{
    rcv_t r;
    if (rcvid <= 0 || rcvid >= MAXRCV) { errno = ESRCH; return -1; }
    pthread_mutex_lock(&g_mu);
    r = g_rcv[rcvid];
    g_rcv[rcvid].used = 0;
    pthread_mutex_unlock(&g_mu);
    if (!r.used) { errno = ESRCH; return -1; }
    if (r.remote) {
        rep_hdr_t h = { status, err, (uint32_t)(err ? 0 : bytes) };
        if (wr_all(r.fd, &h, sizeof h) != 0) { errno = ESRCH; return -1; }
        if (h.len && wr_all(r.fd, msg, h.len) != 0) { errno = ESRCH; return -1; }
        return 0;
    }
    pthread_mutex_lock(&r.rv->mu);
    if (!r.rv->abandoned) {
        size_t n = (size_t)bytes < r.rv->rcap ? (size_t)bytes : r.rv->rcap;
        if (!err && n) memcpy(r.rv->rbuf, msg, n);
        r.rv->got = n;
        r.rv->status = status;
        r.rv->err = err;
        r.rv->done = 1;
        pthread_cond_signal(&r.rv->cv);
    }
    pthread_mutex_unlock(&r.rv->mu);
    return 0;
}

int MsgReply(int rcvid, int status, const void *msg, int bytes) { return reply_common(rcvid, status, 0, msg, bytes); }
int MsgError(int rcvid, int err) { return reply_common(rcvid, -1, err, NULL, 0); }

int MsgSendPulse(int coid, int priority, int code, int value)
{
    (void)priority;
    if (coid >= LOCAL_COID_BASE && coid < LOCAL_COID_BASE + MAXCH) {
        chan_t *c = &g_ch[coid - LOCAL_COID_BASE];
        ev_t *e;
        if (!c->used) { errno = ESRCH; return -1; }
        e = calloc(1, sizeof *e);
        e->kind = 1;
        e->pulse.code = (int8_t)code;
        e->pulse.value.sival_int = value;
        push(c, e);
        return 0;
    } else {
        int fd = remote_fd(coid);
        req_hdr_t h = { 1, 0, code, value };
        if (fd < 0 || wr_all(fd, &h, sizeof h) != 0) { errno = ESRCH; return -1; }
        return 0;
    }
}

int MsgSend(int coid, const void *smsg, int sbytes, void *rmsg, int rbytes)
{
    uint64_t to = t_timeout_ns;
    t_timeout_ns = 0;

    if (coid >= LOCAL_COID_BASE && coid < LOCAL_COID_BASE + MAXCH) {
        chan_t *c = &g_ch[coid - LOCAL_COID_BASE];
        rv_t *rv;
        ev_t *e;
        int status, err;
        if (!c->used) { errno = ESRCH; return -1; }
        rv = calloc(1, sizeof *rv);
        pthread_mutex_init(&rv->mu, NULL);
        pthread_cond_init(&rv->cv, NULL);
        rv->rbuf = rmsg;
        rv->rcap = (size_t)rbytes;
        e = calloc(1, sizeof *e);
        e->kind = 0;
        e->len = (size_t)sbytes;
        e->buf = malloc((size_t)sbytes + 1);
        memcpy(e->buf, smsg, (size_t)sbytes);
        e->rcvid = rcv_alloc(0, -1, rv);
        push(c, e);
        pthread_mutex_lock(&rv->mu);
        while (!rv->done) {
            if (to) {
                struct timespec ts;
                clock_gettime(CLOCK_REALTIME, &ts);
                ts.tv_sec += (time_t)(to / 1000000000ull);
                ts.tv_nsec += (long)(to % 1000000000ull);
                if (ts.tv_nsec >= 1000000000L) { ts.tv_sec++; ts.tv_nsec -= 1000000000L; }
                if (pthread_cond_timedwait(&rv->cv, &rv->mu, &ts) == ETIMEDOUT && !rv->done) {
                    rv->abandoned = 1;       /* a late reply is discarded; rv leaks once, test double only */
                    pthread_mutex_unlock(&rv->mu);
                    errno = ETIMEDOUT;
                    return -1;
                }
            } else pthread_cond_wait(&rv->cv, &rv->mu);
        }
        status = rv->status;
        err = rv->err;
        pthread_mutex_unlock(&rv->mu);
        free(rv);
        if (err) { errno = err; return -1; }
        return status;
    } else {
        int fd = remote_fd(coid);
        req_hdr_t h = { 0, (uint32_t)sbytes, 0, 0 };
        rep_hdr_t r;
        int rc;
        if (fd < 0) { errno = EBADF; return -1; }
        /* One request/reply exchange at a time per remote connection: a QNX
         * MsgSend is multiplexed by the kernel, but this test double uses a
         * stream socket, so concurrent senders would interleave frames. */
        pthread_mutex_lock(&g_remote_io_mu);
        if (wr_all(fd, &h, sizeof h) != 0 || wr_all(fd, smsg, (size_t)sbytes) != 0) {
            pthread_mutex_unlock(&g_remote_io_mu); errno = ESRCH; return -1;
        }
        rc = rd_all(fd, &r, sizeof r, to ? (int)(to / 1000000ull) + 1 : -1);
        if (rc == -2) {                      /* timed out: the QNX connection survives; retry on it */
            pthread_mutex_unlock(&g_remote_io_mu);
            errno = ETIMEDOUT;
            return -1;
        }
        if (rc != 0) { pthread_mutex_unlock(&g_remote_io_mu); errno = ESRCH; return -1; }
        if (r.len) {
            char *tmp = malloc(r.len);
            if (rd_all(fd, tmp, r.len, -1) != 0) {
                pthread_mutex_unlock(&g_remote_io_mu); free(tmp); errno = ESRCH; return -1;
            }
            memcpy(rmsg, tmp, r.len < (uint32_t)rbytes ? r.len : (uint32_t)rbytes);
            free(tmp);
        }
        pthread_mutex_unlock(&g_remote_io_mu);
        if (r.err) { errno = r.err; return -1; }
        return r.status;
    }
}

/* ---------------------------------------------------- SIGEV_PULSE timers */
typedef struct { int coid, prio, code, value; } pulse_cl_t;

static void pulse_thunk(union sigval sv)
{
    pulse_cl_t *p = sv.sival_ptr;
    MsgSendPulse(p->coid, p->prio, p->code, p->value);
}

void mock_sigev_pulse_init(struct sigevent *ev, int coid, int prio, int code, int value)
{
    pulse_cl_t *p = malloc(sizeof *p);
    *p = (pulse_cl_t){ coid, prio, code, value };
    memset(ev, 0, sizeof *ev);
    ev->sigev_notify = SIGEV_THREAD;
    ev->sigev_notify_function = pulse_thunk;
    ev->sigev_value.sival_ptr = p;
}
