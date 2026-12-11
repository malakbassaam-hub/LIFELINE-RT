/*
 * ll_bus.c - LIFELINE action journal bus (isolated QNX process).
 *
 * Why it exists: the decision engine's state is a pure function of the ordered
 * list of operator/scenario actions applied to it (the engine is deterministic
 * and its provenance ledger is hash-chained). The bus keeps that ordered action
 * journal in a *separate address space*. If the engine process dies, the
 * supervisor restarts it and it replays the journal; the replayed ledger head
 * must equal the head recorded here, so recovery is verified, not assumed.
 *
 * QNX mechanisms used:
 *   - name_attach() + a pool of worker threads in MsgReceive() on one channel.
 *     A worker thread inherits the priority of the client it is serving (the
 *     QNX message-passing priority-inheritance rule), so a high-priority
 *     operator "decide" is not queued behind a low-priority bulk feed.
 *   - journal lock is a PTHREAD_PRIO_INHERIT mutex: a low-priority holder is
 *     boosted when a high-priority thread blocks on it (bounded inversion).
 *   - fixed-size messages, no allocation on the request path except the
 *     journal entry itself.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <getopt.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <unistd.h>

#include "llrt.h"

#define MAX_ENTRIES 50000
#define MAX_BYTES (32ull * 1024ull * 1024ull)   /* bounded journal memory: no unbounded growth */
#define MAX_THREADS 8

typedef struct {
    uint64_t seq;
    char     sid[LL_KEY_MAX];
    char     head[LL_HEAD_MAX];
    uint32_t len;
    char    *data;
} entry_t;

static entry_t        *g_e;
static size_t          g_n, g_cap, g_bytes;
static uint64_t        g_seq, g_appends, g_compactions, g_served;
static ll_hist_t       g_svc;       /* service time inside the handler */
static pthread_mutex_t g_mu;
static name_attach_t  *g_att;
static int             g_prio = 40, g_threads = 4;

static void compact_session(const char *sid)
{
    size_t i, w = 0;
    for (i = 0; i < g_n; i++) {
        if (strcmp(g_e[i].sid, sid) == 0) {
            g_bytes -= g_e[i].len;
            free(g_e[i].data);
            continue;
        }
        g_e[w++] = g_e[i];
    }
    g_n = w;
    g_compactions++;
}

static int journal_append(ll_req_t *rq, ll_rep_t *rep)
{
    entry_t *e;
    char *copy;

    if (rq->len >= LL_DATA_MAX) return EMSGSIZE;   /* keep room for NUL */
    rq->key[LL_KEY_MAX - 1] = 0;                   /* never trust a client to terminate */
    rq->head[LL_HEAD_MAX - 1] = 0;
    if (rq->i0 == 2) {         /* resync request from the engine: drop everything, it will resend */
        size_t i;
        for (i = 0; i < g_n; i++) free(g_e[i].data);
        g_n = 0;
        g_bytes = 0;
        g_compactions++;
        rep->i0 = 0;
        return 0;
    }
    if (rq->i0 == 1)           /* session reset: everything before it is irrelevant */
        compact_session(rq->key);
    if (g_n >= MAX_ENTRIES) return ENOSPC;
    if (g_bytes + rq->len > MAX_BYTES) return ENOSPC;
    if (g_n == g_cap) {
        size_t nc = g_cap ? g_cap * 2 : 256;
        entry_t *ne = realloc(g_e, nc * sizeof *ne);
        if (!ne) return ENOMEM;
        g_e = ne;
        g_cap = nc;
    }
    copy = malloc(rq->len + 1);
    if (!copy) return ENOMEM;
    memcpy(copy, rq->data, rq->len);
    copy[rq->len] = 0;
    e = &g_e[g_n++];
    e->seq = ++g_seq;
    snprintf(e->sid, sizeof e->sid, "%s", rq->key);
    snprintf(e->head, sizeof e->head, "%s", rq->head);
    e->len = rq->len;
    e->data = copy;
    g_bytes += rq->len;
    g_appends++;
    rep->u0 = e->seq;
    rep->i0 = (int32_t)g_n;
    return 0;
}

static void status_json(ll_rep_t *rep)
{
    int n = snprintf(rep->data, sizeof rep->data,
        "{\"service\":\"bus\",\"platform\":\"%s\",\"pid\":%d,\"worker_threads\":%d,\"base_priority\":%d,"
        "\"entries\":%zu,\"bytes\":%zu,\"bytes_cap\":%llu,\"appends\":%llu,\"compactions\":%llu,\"served\":%llu,"
        "\"service_us\":{\"avg\":%.1f,\"p99\":%.1f,\"max\":%.1f}}",
        ll_platform(), (int)getpid(), g_threads, g_prio, g_n, g_bytes, (unsigned long long)MAX_BYTES,
        (unsigned long long)g_appends, (unsigned long long)g_compactions, (unsigned long long)g_served,
        g_svc.count ? (double)g_svc.sum_ns / (double)g_svc.count / 1e3 : 0.0,
        ll_hist_pct_ns(&g_svc, 99.0) / 1e3, g_svc.max_ns / 1e3);
    rep->len = (uint32_t)(n < (int)sizeof rep->data ? n : (int)sizeof rep->data - 1);
}

static void handle(int rcvid, ll_req_t *rq)
{
    static __thread ll_rep_t rep;
    uint64_t t0 = ll_now_ns();
    int rc = 0;

    memset(&rep, 0, offsetof(ll_rep_t, data));
    rep.data[0] = 0;
    if (rq->version != LL_PROTO_VERSION) {
        rep.status = EPROTO;
    } else {
        pthread_mutex_lock(&g_mu);
        switch (rq->type) {
        case LL_MSG_PING:
            rep.u0 = ll_now_ns();
            break;
        case LL_MSG_JOURNAL_APPEND:
            rc = journal_append(rq, &rep);
            break;
        case LL_MSG_JOURNAL_COUNT:
            rep.i0 = (int32_t)g_n;
            break;
        case LL_MSG_JOURNAL_GET:
            if (rq->i0 < 0 || (size_t)rq->i0 >= g_n) { rc = ENOENT; break; }
            {
                entry_t *e = &g_e[rq->i0];
                rep.u0 = e->seq;
                rep.len = e->len;
                memcpy(rep.data, e->data, e->len);
                rep.data[e->len] = 0;
                snprintf(rep.head, sizeof rep.head, "%s", e->head);
                snprintf(rep.key, sizeof rep.key, "%s", e->sid);
            }
            break;
        case LL_MSG_BUS_STATUS:
            status_json(&rep);
            break;
        default:
            rc = ENOSYS;
        }
        g_served++;
        pthread_mutex_unlock(&g_mu);
        rep.status = rc;
    }
    ll_hist_add(&g_svc, ll_now_ns() - t0);
    MsgReply(rcvid, 0, &rep, offsetof(ll_rep_t, data) + rep.len + 1);
}

static void *worker(void *arg)
{
    union { uint16_t type; struct _pulse pulse; ll_req_t req; } *r = malloc(sizeof *r);
    struct _msg_info info;
    int rcvid;

    (void)arg;
    ll_rt_setup(g_prio, 0);   /* base priority; raised per request by inheritance */
    for (;;) {
        rcvid = MsgReceive(g_att->chid, r, sizeof *r, &info);
        if (rcvid == -1) {
            if (errno == EINTR) continue;
            break;
        }
        if (rcvid == 0) {
            if (r->pulse.code == _PULSE_CODE_DISCONNECT) ConnectDetach(r->pulse.scoid);
            else if (r->pulse.code == _PULSE_CODE_UNBLOCK) MsgError(r->pulse.value.sival_int, EINTR);
            continue;
        }
        handle(rcvid, &r->req);
    }
    free(r);
    return NULL;
}

int main(int argc, char **argv)
{
    pthread_mutexattr_t ma;
    pthread_t th[MAX_THREADS];
    int i, opt;

    while ((opt = getopt(argc, argv, "p:n:")) != -1) {
        if (opt == 'p') g_prio = atoi(optarg);
        else if (opt == 'n') g_threads = atoi(optarg);
    }
    if (g_threads < 1) g_threads = 1;
    if (g_threads > MAX_THREADS) g_threads = MAX_THREADS;
    ll_hist_init(&g_svc);

    pthread_mutexattr_init(&ma);
#ifdef PTHREAD_PRIO_INHERIT
    pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_INHERIT);
#endif
    pthread_mutex_init(&g_mu, &ma);

    ll_rt_setup(g_prio, 1);
    g_att = name_attach(NULL, LL_NAME_BUS, 0);
    if (!g_att) { perror("bus: name_attach"); return 1; }
    ll_drop_abilities(0);
    fprintf(stderr, "bus: up platform=%s base_prio=%d workers=%d\n", ll_platform(), g_prio, g_threads);

    for (i = 0; i < g_threads; i++)
        pthread_create(&th[i], NULL, worker, NULL);
    for (i = 0; i < g_threads; i++)
        pthread_join(th[i], NULL);
    name_detach(g_att, 0);
    return 1;
}
