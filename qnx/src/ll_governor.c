/*
 * ll_governor.c - LIFELINE deadline governor (isolated QNX process).
 *
 * What it does, using QNX-native mechanisms:
 *   - a CLOCK_MONOTONIC periodic timer delivers a *pulse* (SIGEV_PULSE) to this
 *     process's own channel every 1/tick_hz seconds. The pulse is the scheduling
 *     heartbeat: each tick measures its own release jitter and checks deadlines.
 *   - the decision engine brackets each pipeline stage with STAGE_BEGIN/STAGE_END
 *     native messages carrying a declared time budget. The governor detects a
 *     deadline overrun *while the stage is still running* (on a tick), not only
 *     after it finishes.
 *   - the engine sends a HEARTBEAT message every ~200 ms. If heartbeats stop for
 *     stall_ms the governor sends a non-blocking pulse (MsgSendPulse) to the
 *     supervisor, which restarts the engine. A hung engine cannot block this path.
 *   - runs at a fixed SCHED_FIFO priority above the engine, memory locked.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <getopt.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <sys/netmgr.h>
#include <unistd.h>

#include "llrt.h"

#define MAX_STAGES 16
#define MAX_ACTIVE 64

typedef struct {
    char     name[LL_KEY_MAX];
    uint64_t count, misses, inflight_overruns, last_ns, sum_ns, max_ns, budget_us;
} stage_t;

typedef struct {
    uint64_t token, begin_ns, budget_ns;
    int      stage, flagged, used;
} active_t;

static stage_t  g_stage[MAX_STAGES];
static int      g_nstage;
static active_t g_active[MAX_ACTIVE];
static uint64_t g_token;

static ll_hist_t g_jitter;
static uint64_t  g_ticks, g_next_tick_ns, g_period_ns;
static uint64_t  g_last_hb_ns, g_hb_count, g_stalls_reported, g_engine_pid, g_last_stall_ns;
static int       g_engine_seen, g_stall_latched;
static uint64_t  g_stall_ns = 1500ull * 1000000ull;
static int       g_prio = 50, g_rt_applied, g_tick_hz = 100;
static int       g_sup_coid = -1;

static int find_stage(const char *name, uint64_t budget_us)
{
    int i;
    for (i = 0; i < g_nstage; i++)
        if (strcmp(g_stage[i].name, name) == 0) { g_stage[i].budget_us = budget_us; return i; }
    if (g_nstage >= MAX_STAGES)
        return -1;
    memset(&g_stage[g_nstage], 0, sizeof g_stage[0]);
    snprintf(g_stage[g_nstage].name, sizeof g_stage[0].name, "%s", name);
    g_stage[g_nstage].budget_us = budget_us;
    return g_nstage++;
}

static void notify_supervisor_stalled(void)
{
    if (g_sup_coid < 0)
        g_sup_coid = name_open(LL_NAME_SUP, 0);
    if (g_sup_coid >= 0) {
        /* Non-blocking by construction: a pulse never blocks the sender. */
        if (MsgSendPulse(g_sup_coid, SIGEV_PULSE_PRIO_INHERIT, LL_PULSE_STALLED, (int)g_engine_pid) == -1) {
            name_close(g_sup_coid);
            g_sup_coid = -1;
        }
    }
}

static void on_tick(void)
{
    uint64_t now = ll_now_ns(), jit;
    int i;

    g_ticks++;
    if (g_next_tick_ns == 0)
        g_next_tick_ns = now;
    jit = now > g_next_tick_ns ? now - g_next_tick_ns : g_next_tick_ns - now;
    if (g_ticks > 1)                       /* first tick has no reference */
        ll_hist_add(&g_jitter, jit);
    g_next_tick_ns += g_period_ns;
    if (now > g_next_tick_ns + 10 * g_period_ns)
        g_next_tick_ns = now + g_period_ns; /* resync after a long suspend */

    for (i = 0; i < MAX_ACTIVE; i++) {
        active_t *a = &g_active[i];
        if (a->used && !a->flagged && now - a->begin_ns > a->budget_ns) {
            a->flagged = 1;
            g_stage[a->stage].inflight_overruns++;
        }
    }
    if (g_engine_seen && !g_stall_latched && now - g_last_hb_ns > g_stall_ns) {
        g_stall_latched = 1;
        g_stalls_reported++;
        g_last_stall_ns = now;
        notify_supervisor_stalled();
    }
}

static void status_json(ll_rep_t *rep)
{
    char *p = rep->data;
    size_t cap = sizeof rep->data, n = 0;
    uint64_t now = ll_now_ns();
    int i;

#define APP(...) do { if (n < cap) n += (size_t)snprintf(p + n, cap - n, __VA_ARGS__); } while (0)
    APP("{\"service\":\"governor\",\"platform\":\"%s\",\"pid\":%d,\"priority\":%d,\"policy\":%d,"
        "\"rt_priority_applied\":%s,\"tick_hz\":%d,\"ticks\":%llu,"
        "\"jitter_us\":{\"samples\":%llu,\"min\":%.1f,\"avg\":%.1f,\"p99\":%.1f,\"max\":%.1f},"
        "\"heartbeat\":{\"engine_seen\":%s,\"engine_pid\":%llu,\"age_ms\":%.1f,\"count\":%llu,\"stalls_reported\":%llu,\"stall_ms\":%llu,\"last_stall_age_ms\":%.1f,\"stalled_now\":%s},"
        "\"stages\":[",
        ll_platform(), (int)getpid(), ll_rt_current_priority(), ll_rt_current_policy(),
        g_rt_applied ? "true" : "false", g_tick_hz, (unsigned long long)g_ticks,
        (unsigned long long)g_jitter.count,
        g_jitter.count ? g_jitter.min_ns / 1e3 : 0.0,
        g_jitter.count ? (double)g_jitter.sum_ns / (double)g_jitter.count / 1e3 : 0.0,
        ll_hist_pct_ns(&g_jitter, 99.0) / 1e3, g_jitter.max_ns / 1e3,
        g_engine_seen ? "true" : "false", (unsigned long long)g_engine_pid,
        g_engine_seen ? (double)(now - g_last_hb_ns) / 1e6 : -1.0,
        (unsigned long long)g_hb_count, (unsigned long long)g_stalls_reported,
        (unsigned long long)(g_stall_ns / 1000000ull),
        g_last_stall_ns ? (double)(now - g_last_stall_ns) / 1e6 : -1.0,
        g_stall_latched ? "true" : "false");
    for (i = 0; i < g_nstage; i++) {
        stage_t *s = &g_stage[i];
        APP("%s{\"name\":\"%s\",\"count\":%llu,\"misses\":%llu,\"inflight_overruns\":%llu,"
            "\"last_us\":%.1f,\"avg_us\":%.1f,\"max_us\":%.1f,\"budget_us\":%llu}",
            i ? "," : "", s->name, (unsigned long long)s->count, (unsigned long long)s->misses,
            (unsigned long long)s->inflight_overruns, s->last_ns / 1e3,
            s->count ? (double)s->sum_ns / (double)s->count / 1e3 : 0.0, s->max_ns / 1e3,
            (unsigned long long)s->budget_us);
    }
    APP("]}");
#undef APP
    rep->len = (uint32_t)(n < cap ? n : cap - 1);
}

static void handle_msg(int rcvid, ll_req_t *rq)
{
    static ll_rep_t rep;
    int i;

    memset(&rep, 0, offsetof(ll_rep_t, data));
    rep.data[0] = 0;
    if (rq->version != LL_PROTO_VERSION) {
        rep.status = EPROTO;
        MsgReply(rcvid, 0, &rep, offsetof(ll_rep_t, data) + 1);
        return;
    }
    switch (rq->type) {
    case LL_MSG_PING:
        rep.u0 = ll_now_ns();
        break;
    case LL_MSG_HEARTBEAT:
        g_last_hb_ns = ll_now_ns();
        g_hb_count++;
        g_engine_seen = 1;
        g_stall_latched = 0;
        g_engine_pid = rq->u0;
        break;
    case LL_MSG_STAGE_BEGIN: {
        int st;
        rq->key[LL_KEY_MAX - 1] = 0;
        st = find_stage(rq->key, rq->u0);
        for (i = 0; st >= 0 && i < MAX_ACTIVE && g_active[i].used; i++)
            ;
        if (st < 0 || i == MAX_ACTIVE) { rep.status = ENOMEM; break; }
        g_active[i] = (active_t){ ++g_token, ll_now_ns(), rq->u0 * 1000ull, st, 0, 1 };
        rep.u0 = g_active[i].token;
        break;
    }
    case LL_MSG_STAGE_END: {
        uint64_t now = ll_now_ns();
        for (i = 0; i < MAX_ACTIVE; i++)
            if (g_active[i].used && g_active[i].token == rq->u0)
                break;
        if (i == MAX_ACTIVE) { rep.status = ENOENT; break; }
        {
            active_t *a = &g_active[i];
            stage_t *s = &g_stage[a->stage];
            uint64_t el = now - a->begin_ns;
            s->count++;
            s->last_ns = el;
            s->sum_ns += el;
            if (el > s->max_ns) s->max_ns = el;
            if (el > a->budget_ns) s->misses++;
            rep.u0 = el / 1000ull;
            rep.i0 = el > a->budget_ns;
            a->used = 0;
        }
        break;
    }
    case LL_MSG_GOV_STATUS:
        status_json(&rep);
        break;
    default:
        rep.status = ENOSYS;
    }
    MsgReply(rcvid, 0, &rep, offsetof(ll_rep_t, data) + rep.len + 1);
}

int main(int argc, char **argv)
{
    static union { uint16_t type; struct _pulse pulse; ll_req_t req; } r;
    name_attach_t *att;
    struct sigevent ev;
    struct itimerspec it;
    timer_t tid;
    int selfcoid, rcvid, opt;
    struct _msg_info info;

    while ((opt = getopt(argc, argv, "p:t:s:")) != -1) {
        if (opt == 'p') g_prio = atoi(optarg);
        else if (opt == 't') g_tick_hz = atoi(optarg);
        else if (opt == 's') g_stall_ns = (uint64_t)atoll(optarg) * 1000000ull;
    }
    if (g_tick_hz < 1 || g_tick_hz > 1000) g_tick_hz = 100;
    g_period_ns = 1000000000ull / (uint64_t)g_tick_hz;
    ll_hist_init(&g_jitter);

    g_rt_applied = ll_rt_setup(g_prio, 1);
    att = name_attach(NULL, LL_NAME_GOV, 0);
    if (!att) { perror("governor: name_attach"); return 1; }

    selfcoid = ConnectAttach(ND_LOCAL_NODE, 0, att->chid, _NTO_SIDE_CHANNEL, 0);
    if (selfcoid == -1) { perror("governor: ConnectAttach"); return 1; }

    SIGEV_PULSE_INIT(&ev, selfcoid, SIGEV_PULSE_PRIO_INHERIT, LL_PULSE_TICK, 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, &tid) == -1) { perror("governor: timer_create"); return 1; }
    it.it_value.tv_sec = 0;
    it.it_value.tv_nsec = (long)g_period_ns;
    it.it_interval = it.it_value;
    if (timer_settime(tid, 0, &it, NULL) == -1) { perror("governor: timer_settime"); return 1; }

    ll_drop_abilities(0);
    fprintf(stderr, "governor: up platform=%s prio=%d rt_applied=%d tick=%dHz\n",
            ll_platform(), ll_rt_current_priority(), g_rt_applied, g_tick_hz);

    for (;;) {
        rcvid = MsgReceive(att->chid, &r, sizeof r, &info);
        if (rcvid == -1) {
            if (errno == EINTR) continue;
            perror("governor: MsgReceive");
            break;
        }
        if (rcvid == 0) {
            switch (r.pulse.code) {
            case LL_PULSE_TICK:        on_tick(); break;
            case _PULSE_CODE_DISCONNECT: ConnectDetach(r.pulse.scoid); break;
            case _PULSE_CODE_UNBLOCK:    MsgError(r.pulse.value.sival_int, EINTR); break;
            default: break;
            }
            continue;
        }
        handle_msg(rcvid, &r.req);
    }
    name_detach(att, 0);
    return 1;
}
