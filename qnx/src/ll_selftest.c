/*
 * ll_selftest.c - measured QNX evidence for LIFELINE.
 *
 * Writes qnx_evidence.json. It never claims QNX: the "genuine_qnx" field is true
 * only if this binary was compiled for __QNXNTO__, is not the host test double,
 * and uname() reports sysname "QNX" at run time.
 *
 * Experiments (each answers "why QNX?" with a number):
 *   1. timer_pulse_jitter   1 kHz CLOCK_MONOTONIC SIGEV_PULSE release jitter:
 *                           idle / RT priority under CPU hogs / low priority under hogs.
 *   2. priority_inheritance MsgSend round-trip from a priority-45 client to a
 *                           priority-10 server while priority-20 hogs saturate every CPU,
 *                           with normal channels (server inherits client priority)
 *                           versus _NTO_CHF_FIXED_PRIORITY (it does not = classic inversion).
 *   3. bounded_ipc          TimerTimeout() bounds a MsgSend to a server that never replies.
 *   4. recovery (--live)    kill each service via the supervisor and time recovery.
 *
 * WARNING: experiments 1 and 2 saturate all CPUs with priority-20 threads for a
 * few seconds. Run on a QNX target/QEMU image, not on a machine you are using.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <getopt.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <sys/netmgr.h>
#include <sys/utsname.h>
#include <unistd.h>

#include "llclient.h"

static volatile int g_stop_hogs;
static int g_rt_ok = 1;          /* cleared if any SCHED_FIFO request failed */
static int g_ncpu = 1;
static FILE *g_out;

typedef union { uint16_t type; struct _pulse pulse; char raw[64]; } rx_t;

static pthread_t start_thread(void *(*fn)(void *), void *arg, int prio)
{
    pthread_t t;
    pthread_attr_t at;
#if !defined(LL_HOST_MOCK)
    struct sched_param sp;
#endif
    pthread_attr_init(&at);
#if defined(LL_HOST_MOCK)
    (void)prio;                       /* the host test double does not model the scheduler */
    pthread_create(&t, &at, fn, arg);
#else
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = prio;
    pthread_attr_setinheritsched(&at, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&at, SCHED_FIFO);
    pthread_attr_setschedparam(&at, &sp);
    if (pthread_create(&t, &at, fn, arg) != 0) {
        g_rt_ok = 0;                                   /* e.g. EPERM: not allowed to use RT priorities */
        pthread_create(&t, NULL, fn, arg);
    }
#endif
    pthread_attr_destroy(&at);
    return t;
}

static void *hog(void *a)
{
    volatile unsigned long x = 0;
    (void)a;
    while (!g_stop_hogs) x++;
    return NULL;
}

typedef struct { pthread_t t[64]; int n; } hogs_t;

static void hogs_start(hogs_t *h, int prio)
{
    int i;
    g_stop_hogs = 0;
    h->n = g_ncpu < 64 ? g_ncpu : 64;
    for (i = 0; i < h->n; i++) h->t[i] = start_thread(hog, NULL, prio);
}

static void hogs_stop(hogs_t *h)
{
    int i;
    g_stop_hogs = 1;
    for (i = 0; i < h->n; i++) pthread_join(h->t[i], NULL);
}

/* ----------------------------------------------------- 1. timer pulse jitter */
typedef struct { int run_ms, hz; ll_hist_t h; uint64_t ticks; } jit_t;

static void *jitter_thread(void *arg)
{
    jit_t *j = arg;
    rx_t r;
    int chid = ChannelCreate(0), coid = ConnectAttach(ND_LOCAL_NODE, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    struct itimerspec it;
    timer_t tid;
    uint64_t period = 1000000000ull / (uint64_t)j->hz, next, start = ll_now_ns(), now;

    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, 7, 0);
    timer_create(CLOCK_MONOTONIC, &ev, &tid);
    it.it_value.tv_sec = 0;
    it.it_value.tv_nsec = (long)period;
    it.it_interval = it.it_value;
    next = ll_now_ns() + period;
    timer_settime(tid, 0, &it, NULL);
    ll_hist_init(&j->h);
    for (;;) {
        int rc = MsgReceive(chid, &r, sizeof r, NULL);
        if (rc != 0) continue;
        now = ll_now_ns();
        j->ticks++;
        ll_hist_add(&j->h, now > next ? now - next : next - now);
        next += period;
        if (now - start > (uint64_t)j->run_ms * 1000000ull) break;
    }
    timer_delete(tid);
    ConnectDetach(coid);
    ChannelDestroy(chid);
    return NULL;
}

static void jitter_case(const char *label, int thread_prio, int hog_prio, int first)
{
    hogs_t h = { .n = 0 };
    jit_t j = { .run_ms = 1000, .hz = 1000 };
    pthread_t t;
    uint64_t t0 = ll_now_ns();
    int waited = 0;

    if (hog_prio > 0) hogs_start(&h, hog_prio);
    t = start_thread(jitter_thread, &j, thread_prio);
    /* A starved low-priority thread may never finish; give up after 4 s wall time
     * (this main thread runs at a priority above the hogs so it can do so). */
    while (ll_now_ns() - t0 < 4000000000ull) {
        usleep(50000);
        if (j.h.count && ll_now_ns() - t0 > (uint64_t)(j.run_ms + 300) * 1000000ull) { waited = 1; break; }
    }
    if (hog_prio > 0) hogs_stop(&h);
    pthread_join(t, NULL);
    (void)waited;
    fprintf(g_out, "%s    {\"case\":\"%s\",\"thread_priority\":%d,\"hog_priority\":%d,\"hogs\":%d,"
            "\"ticks\":%llu,\"jitter_us\":{\"p50\":%.1f,\"p99\":%.1f,\"max\":%.1f}}",
            first ? "" : ",\n", label, thread_prio, hog_prio, h.n, (unsigned long long)j.ticks,
            ll_hist_pct_ns(&j.h, 50) / 1e3, ll_hist_pct_ns(&j.h, 99) / 1e3, j.h.max_ns / 1e3);
}

/* ------------------------------------------- 2. priority inheritance (IPC) */
typedef struct { int chid; } srv_t;

static void *echo_server(void *arg)
{
    srv_t *s = arg;
    static rx_t r;
    for (;;) {
        int rcvid = MsgReceive(s->chid, &r, sizeof r, NULL);
        if (rcvid > 0) MsgReply(rcvid, 0, "ok", 2);
        else if (rcvid == 0 && r.pulse.code == 9) break;      /* stop pulse */
    }
    return NULL;
}

static void inherit_case(const char *label, unsigned chflags, int first, int nmsg)
{
    hogs_t h;
    srv_t s;
    pthread_t srv;
    int coid, i, timeouts = 0;
    ll_hist_t hist;
    char rep[8];
    uint64_t to = 100ull * 1000000ull;   /* 100 ms bound per message */

    s.chid = ChannelCreate(chflags);
    coid = ConnectAttach(ND_LOCAL_NODE, 0, s.chid, _NTO_SIDE_CHANNEL, 0);
    srv = start_thread(echo_server, &s, 10);      /* low-priority server */
    usleep(20000);
    hogs_start(&h, 20);                           /* medium-priority CPU hogs on every CPU */
    usleep(20000);
    ll_hist_init(&hist);
    for (i = 0; i < nmsg; i++) {                  /* this thread: priority 40 */
        uint64_t t0 = ll_now_ns(), deadline = ll_timeout_after_ns(to);
        TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &deadline, NULL);
        if (MsgSend(coid, "go", 2, rep, sizeof rep) == -1) timeouts++;
        else ll_hist_add(&hist, ll_now_ns() - t0);
    }
    hogs_stop(&h);
    MsgSendPulse(coid, SIGEV_PULSE_PRIO_INHERIT, 9, 0);
    pthread_join(srv, NULL);
    ConnectDetach(coid);
    ChannelDestroy(s.chid);
    fprintf(g_out, "%s    {\"case\":\"%s\",\"messages\":%d,\"completed\":%llu,\"timeouts_100ms\":%d,"
            "\"round_trip_us\":{\"p50\":%.1f,\"p99\":%.1f,\"max\":%.1f}}",
            first ? "" : ",\n", label, nmsg, (unsigned long long)hist.count, timeouts,
            ll_hist_pct_ns(&hist, 50) / 1e3, ll_hist_pct_ns(&hist, 99) / 1e3, hist.max_ns / 1e3);
}

/* --------------------------------------------------- 3. bounded IPC timeout */
static void *mute_server(void *arg)
{
    int chid = *(int *)arg;
    static rx_t r;
    int rcvid = MsgReceive(chid, &r, sizeof r, NULL);   /* receives, never replies */
    (void)rcvid;
    sleep(2);
    return NULL;
}

static void bounded_case(void)
{
    int chid = ChannelCreate(0), coid = ConnectAttach(ND_LOCAL_NODE, 0, chid, _NTO_SIDE_CHANNEL, 0);
    pthread_t t = start_thread(mute_server, &chid, 10);
    uint64_t to = 50ull * 1000000ull, t0;
    char rep[4];
    int rc;
    usleep(20000);
    t0 = ll_now_ns();
    {   uint64_t deadline = ll_timeout_after_ns(to);
        TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &deadline, NULL);
    }
    rc = MsgSend(coid, "x", 1, rep, sizeof rep);
    fprintf(g_out, "    \"requested_ms\":50,\"measured_ms\":%.2f,\"errno_is_ETIMEDOUT\":%s,\"returned\":%d\n",
            (double)(ll_now_ns() - t0) / 1e6, (rc == -1 && errno == ETIMEDOUT) ? "true" : "false", rc);
    pthread_join(t, NULL);
    ConnectDetach(coid);
    ChannelDestroy(chid);
}

/* ------------------------------------------------------- 4. live recovery */
static void recovery_case(const char *svc, int reps, int first)
{
    int i, ok = 0;
    double sum = 0, mx = 0;
    for (i = 0; i < reps; i++) {
        uint64_t t0, rtt, deadline;
        if (llc_sup_kill(svc) != 0) continue;
        t0 = ll_now_ns();
        deadline = t0 + 10ull * 1000000000ull;
        usleep(2000);
        while (ll_now_ns() < deadline) {
            int rc = !strcmp(svc, "bus") ? llc_ping(LLC_BUS, &rtt) : llc_ping(LLC_GOV, &rtt);
            if (rc == 0) { double ms = (double)(ll_now_ns() - t0) / 1e6; sum += ms; if (ms > mx) mx = ms; ok++; break; }
            usleep(1000);
        }
        usleep(2200000);   /* respect the supervisor's 2 s per-service fault cooldown */
    }
    fprintf(g_out, "%s    {\"service\":\"%s\",\"kills\":%d,\"recovered\":%d,\"avg_ms\":%.1f,\"max_ms\":%.1f}",
            first ? "" : ",\n", svc, reps, ok, ok ? sum / ok : 0.0, mx);
}

int main(int argc, char **argv)
{
    struct utsname u;
    const char *outp = "qnx_evidence.json";
    int opt, live = 0, quick = 0, genuine;

    while ((opt = getopt(argc, argv, "o:lq")) != -1) {
        if (opt == 'o') outp = optarg;
        else if (opt == 'l') live = 1;
        else if (opt == 'q') quick = 1;
    }
    llc_set_fault_token(getenv("LIFELINE_FAULT_TOKEN"));
    g_ncpu = (int)sysconf(_SC_NPROCESSORS_ONLN);
    if (g_ncpu < 1) g_ncpu = 1;
    uname(&u);
    g_out = fopen(outp, "w");
    if (!g_out) { perror("open output"); return 2; }
    {
        struct sched_param sp = { .sched_priority = 45 };
        if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) != 0) g_rt_ok = 0;
        fprintf(stderr, "selftest: main prio=%d rt_ok=%d\n", ll_rt_current_priority(), g_rt_ok);
    }
    genuine =
#if defined(__QNXNTO__) && !defined(LL_HOST_MOCK)
        strcmp(u.sysname, "QNX") == 0;
#else
        0;
#endif
    fprintf(g_out, "{\n  \"tool\":\"ll_selftest\",\"proto\":%d,\n"
            "  \"platform\":\"%s\",\"genuine_qnx\":%s,\n"
            "  \"uname\":{\"sysname\":\"%s\",\"release\":\"%s\",\"version\":\"%s\",\"machine\":\"%s\"},\n"
            "  \"nto_version_macro\":%d,\"cpus\":%d,\"rt_priorities_granted\":%s,\n",
            LL_PROTO_VERSION, ll_platform(), genuine ? "true" : "false",
            u.sysname, u.release, u.version, u.machine,
#ifdef _NTO_VERSION
            _NTO_VERSION,
#else
            0,
#endif
            g_ncpu, g_rt_ok ? "true" : "false");
    {
        struct timespec res;
        clock_getres(CLOCK_MONOTONIC, &res);
        fprintf(g_out, "  \"clock_resolution_ns\":%ld,\n", res.tv_nsec);
    }
    if (!genuine)
        fprintf(g_out, "  \"warning\":\"NOT RUNNING ON QNX: numbers below are from the host test double and prove nothing about QNX\",\n");

    fprintf(g_out, "  \"timer_pulse_jitter\":[\n");
    fprintf(stderr, "selftest: idle jitter start\n");
    jitter_case("idle_rt_priority_50", 50, 0, 1);
    fprintf(stderr, "selftest: idle jitter done\n");
    if (!quick) {
        fprintf(stderr, "selftest: loaded rt jitter start\n");
        jitter_case("loaded_rt_priority_50_vs_hogs_20", 50, 20, 0);
        fprintf(stderr, "selftest: loaded rt jitter done\n");
        fprintf(stderr, "selftest: loaded low jitter start\n");
        jitter_case("loaded_low_priority_10_vs_hogs_20", 10, 20, 0);
        fprintf(stderr, "selftest: loaded low jitter done\n");
    }
    fprintf(g_out, "\n  ],\n  \"priority_inheritance\":[\n");
    fprintf(stderr, "selftest: inherit default start\n");
    inherit_case("inherit_default_channel", 0, 1, 30);
    fprintf(stderr, "selftest: inherit default done\n");
#ifdef _NTO_CHF_FIXED_PRIORITY
    if (getenv("LL_TEST_FIXED")) {
        fprintf(stderr, "selftest: inherit fixed start\n");
        inherit_case("fixed_priority_channel", _NTO_CHF_FIXED_PRIORITY, 0, 3);
        fprintf(stderr, "selftest: inherit fixed done\n");
    }
#endif
    fprintf(g_out, "\n  ],\n  \"bounded_ipc\":{\n");
    fprintf(stderr, "selftest: bounded ipc start\n");
    bounded_case();
    fprintf(stderr, "selftest: bounded ipc done\n");
    fprintf(g_out, "  }");
    if (live) {
        fprintf(g_out, ",\n  \"recovery\":[\n");
        recovery_case("bus", quick ? 3 : 8, 1);
        recovery_case("governor", quick ? 3 : 8, 0);
        fprintf(g_out, "\n  ]");
    }
    fprintf(g_out, "\n}\n");
    fclose(g_out);
    printf("wrote %s (platform=%s genuine_qnx=%s rt_priorities_granted=%s)\n", outp, ll_platform(),
           genuine ? "true" : "false", g_rt_ok ? "true" : "false");
    return 0;
}
