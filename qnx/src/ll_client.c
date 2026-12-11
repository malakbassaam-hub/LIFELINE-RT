/*
 * ll_client.c - client library (libllclient.so) used by the Python engine
 * (via ctypes), by ll_ctl, by the resource manager and by the self-test.
 *
 * Design rules:
 *   - every IPC is bounded: TimerTimeout() arms a kernel timeout on the
 *     SEND and REPLY blocked states, so a wedged service can never wedge the
 *     caller (a decision engine must keep answering its operator).
 *   - connections are lazy and self-healing: when a service is restarted by the
 *     supervisor the stale connection id fails once, is closed, name_open()
 *     is retried, and the call is re-issued exactly once.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include <sys/netmgr.h>

#include "llclient.h"

static const char *const g_names[LLC_N] = { LL_NAME_GOV, LL_NAME_BUS, LL_NAME_SUP };
static int g_coid[LLC_N] = { -1, -1, -1 };
static char g_fault_token[LL_AUTH_MAX];
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;

const char *llc_platform(void) { return ll_platform(); }

static int get_coid(int svc)
{
    int c;
    pthread_mutex_lock(&g_mu);
    if (g_coid[svc] < 0)
        g_coid[svc] = name_open(g_names[svc], 0);
    c = g_coid[svc];
    pthread_mutex_unlock(&g_mu);
    return c;
}

static void drop_coid(int svc, int coid)
{
    pthread_mutex_lock(&g_mu);
    if (g_coid[svc] == coid) {
        name_close(coid);
        g_coid[svc] = -1;
    }
    pthread_mutex_unlock(&g_mu);
}

int llc_call(int svc, ll_req_t *rq, ll_rep_t *rp)
{
    int attempt, coid, n;
    uint64_t timeout_ns = (uint64_t)LL_CALL_TIMEOUT_MS * 1000000ull;
    size_t sendlen;

    if (svc < 0 || svc >= LLC_N)
        return -EINVAL;
    if (rq->len >= LL_DATA_MAX)        /* keep room for the terminating NUL */
        return -EMSGSIZE;
    rq->version = LL_PROTO_VERSION;
    sendlen = offsetof(ll_req_t, data) + rq->len;

    for (attempt = 0; attempt < 2; attempt++) {
        coid = get_coid(svc);
        if (coid < 0)
            return -ENOENT;
        /* Bound both the wait for the server to receive and the wait for its reply. */
        {   /* absolute deadline on CLOCK_MONOTONIC (QNX TimerTimeout semantics) */
            uint64_t deadline = ll_timeout_after_ns(timeout_ns);
            TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &deadline, NULL);
        }
        memset(rp, 0, offsetof(ll_rep_t, data));
        n = MsgSend(coid, rq, sendlen, rp, sizeof *rp);
        if (n != -1)
            return rp->status ? -rp->status : 0;
        if (errno == ETIMEDOUT)
            return -ETIMEDOUT;       /* service is alive but slow: do not tear down the connection */
        drop_coid(svc, coid);        /* ESRCH/EBADF/...: service restarted; reconnect once */
    }
    return -ECONNRESET;
}

static void req_init(ll_req_t *rq, int type)
{
    memset(rq, 0, offsetof(ll_req_t, data));
    rq->type = (uint16_t)type;
}

int llc_connect(void)
{
    int mask = 0, i;
    for (i = 0; i < LLC_N; i++)
        if (get_coid(i) >= 0)
            mask |= 1 << i;
    return mask;
}

void llc_close(void)
{
    int i;
    pthread_mutex_lock(&g_mu);
    for (i = 0; i < LLC_N; i++)
        if (g_coid[i] >= 0) { name_close(g_coid[i]); g_coid[i] = -1; }
    pthread_mutex_unlock(&g_mu);
}

int llc_ping(int svc, uint64_t *rtt_ns)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    uint64_t t0 = ll_now_ns();
    int rc;
    req_init(&rq, LL_MSG_PING);
    rc = llc_call(svc, &rq, &rp);
    if (rtt_ns) *rtt_ns = ll_now_ns() - t0;
    return rc;
}

int llc_heartbeat(uint64_t pid)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    req_init(&rq, LL_MSG_HEARTBEAT);
    rq.u0 = pid;
    return llc_call(LLC_GOV, &rq, &rp);
}

int llc_stage_begin(const char *name, uint64_t budget_us, uint64_t *token)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    int rc;
    req_init(&rq, LL_MSG_STAGE_BEGIN);
    snprintf(rq.key, sizeof rq.key, "%s", name ? name : "stage");
    rq.u0 = budget_us;
    rc = llc_call(LLC_GOV, &rq, &rp);
    if (rc == 0 && token) *token = rp.u0;
    return rc;
}

int llc_stage_end(uint64_t token, uint64_t *elapsed_us, int *missed)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    int rc;
    req_init(&rq, LL_MSG_STAGE_END);
    rq.u0 = token;
    rc = llc_call(LLC_GOV, &rq, &rp);
    if (rc == 0) {
        if (elapsed_us) *elapsed_us = rp.u0;
        if (missed) *missed = rp.i0;
    }
    return rc;
}

int llc_journal_append(const char *sid, const char *data, uint32_t len, const char *head, int is_reset, uint64_t *seq, int *count)
{
    static __thread ll_req_t rq;
    static __thread ll_rep_t rp;
    int rc;
    if (len >= LL_DATA_MAX)
        return -EMSGSIZE;
    req_init(&rq, LL_MSG_JOURNAL_APPEND);
    snprintf(rq.key, sizeof rq.key, "%s", sid ? sid : "default");
    snprintf(rq.head, sizeof rq.head, "%s", head ? head : "");
    rq.i0 = is_reset ? 1 : 0;
    rq.len = len;
    memcpy(rq.data, data, len);
    rc = llc_call(LLC_BUS, &rq, &rp);
    if (rc == 0) {
        if (seq) *seq = rp.u0;
        if (count) *count = rp.i0;
    }
    return rc;
}

int llc_journal_clear(void)
{
    static __thread ll_req_t rq;
    static __thread ll_rep_t rp;
    req_init(&rq, LL_MSG_JOURNAL_APPEND);
    rq.i0 = 2;
    return llc_call(LLC_BUS, &rq, &rp);
}

int llc_journal_count(void)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    int rc;
    req_init(&rq, LL_MSG_JOURNAL_COUNT);
    rc = llc_call(LLC_BUS, &rq, &rp);
    return rc == 0 ? rp.i0 : rc;
}

int llc_journal_get(int idx, char *sid, size_t sidsz, char *head, size_t headsz, char *data, size_t datasz)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    int rc;
    req_init(&rq, LL_MSG_JOURNAL_GET);
    rq.i0 = idx;
    rc = llc_call(LLC_BUS, &rq, &rp);
    if (rc != 0)
        return rc;
    if (rp.len + 1 > datasz)
        return -EMSGSIZE;
    snprintf(sid, sidsz, "%s", rp.key);
    snprintf(head, headsz, "%s", rp.head);
    memcpy(data, rp.data, rp.len + 1);
    return (int)rp.len;
}

int llc_service_json(int svc, char *buf, size_t n)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    int type = svc == LLC_GOV ? LL_MSG_GOV_STATUS : svc == LLC_BUS ? LL_MSG_BUS_STATUS : LL_MSG_SUP_STATUS;
    int rc;
    req_init(&rq, type);
    rc = llc_call(svc, &rq, &rp);
    if (rc != 0)
        return rc;
    snprintf(buf, n, "%s", rp.data);
    return (int)rp.len;
}

int llc_status_json(char *buf, size_t n)
{
    static const char *const label[LLC_N] = { "gov", "bus", "sup" };
    char part[LL_DATA_MAX];
    size_t w = 0;
    int i;
    w += (size_t)snprintf(buf + w, n - w, "{\"platform\":\"%s\"", ll_platform());
    for (i = 0; i < LLC_N && w < n; i++) {
        int rc = llc_service_json(i, part, sizeof part);
        if (rc >= 0)
            w += (size_t)snprintf(buf + w, n - w, ",\"%s\":%s", label[i], part);
        else
            w += (size_t)snprintf(buf + w, n - w, ",\"%s\":{\"up\":false,\"error\":%d}", label[i], rc);
    }
    if (w < n)
        w += (size_t)snprintf(buf + w, n - w, "}");
    return (int)w;
}

void llc_set_fault_token(const char *token)
{
    snprintf(g_fault_token, sizeof g_fault_token, "%s", token ? token : "");
}

int llc_sup_kill(const char *service)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    req_init(&rq, LL_MSG_SUP_KILL);
    snprintf(rq.key, sizeof rq.key, "%s", service);
    snprintf(rq.auth, sizeof rq.auth, "%s", g_fault_token);
    return llc_call(LLC_SUP, &rq, &rp);
}

int llc_sup_events(char *buf, size_t n)
{
    ll_req_t rq;
    static __thread ll_rep_t rp;
    int rc;
    req_init(&rq, LL_MSG_SUP_EVENTS);
    rc = llc_call(LLC_SUP, &rq, &rp);
    if (rc != 0)
        return rc;
    snprintf(buf, n, "%s", rp.data);
    return (int)rp.len;
}
