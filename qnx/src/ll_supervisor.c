/*
 * ll_supervisor.c - LIFELINE process supervisor and fault-recovery measurer.
 *
 * Microkernel architecture in practice: the bus, governor, resource manager
 * and decision engine are *separate processes with separate address spaces*.
 * A crash in any one of them cannot corrupt another; the supervisor notices
 * and restarts it, and records how long recovery took.
 *
 * QNX mechanisms: name_attach() control channel; a reaper thread converts
 * SIGCHLD-style death notification into a *pulse* (MsgSendPulse) on the main
 * channel, so one MsgReceive() loop handles messages, pulses and timers;
 * a periodic CLOCK_MONOTONIC timer pulse drives readiness polling and restart
 * back-off; governor "engine stalled" pulses arrive on the same channel.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <getopt.h>
#include <netinet/in.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <sys/netmgr.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <stdarg.h>

#include "llrt.h"
#include "llclient.h"

extern char **environ;

enum { ST_DOWN = 0, ST_STARTING, ST_UP, ST_GIVEN_UP };
static const char *const ST_NAME[] = { "down", "starting", "up", "given_up" };

typedef struct {
    const char *name;
    char       *argv[10];
    const char *ready_name;      /* name_open() readiness, or NULL */
    const char *ready_path;      /* filesystem-path readiness (resource manager), or NULL */
    int         ready_port;      /* TCP readiness, or 0 */
    int         enabled;
    pid_t       pid;
    int         state;
    int         restarts, fails, stall_kills;
    uint64_t    started_ns, died_ns, restart_at_ns;
    double      last_recovery_ms, max_recovery_ms, sum_recovery_ms;
    int         recoveries;
} child_t;

#define NCHILD 4
static child_t g_c[NCHILD];
static int g_selfcoid = -1, g_stop;
static char g_bindir[256] = ".", g_appdir[256] = "../app", g_python[128] = "python3", g_host[64] = "127.0.0.1";
static int g_port = 8000, g_prio = 55, g_rt_applied, g_poll_ms = 10;
static uint64_t g_boot_ns;
static int g_faults_enabled, g_fault_token_set;
static char g_fault_token[LL_AUTH_MAX];
static uint64_t g_last_fault_ns[NCHILD];

/* Recovery timeline: a bounded in-process ring of real supervisor events. */
enum { EV_STARTED, EV_FAULT_INJECTED, EV_FAULT_DETECTED, EV_WATCHDOG, EV_HEALTH,
       EV_RESTART_SCHEDULED, EV_PROCESS_RESTARTED, EV_RECOVERY_DONE, EV_GIVEN_UP, EV_KIND_N };
static const char *const EV_NAME[EV_KIND_N] = {
    "supervisor_started", "fault_injected", "fault_detected", "watchdog_triggered", "health_check_failed",
    "restart_scheduled", "process_restarted", "recovery_completed", "given_up"
};
#define EV_MAX 24
typedef struct { uint64_t seq, at_ns; int kind; char service[20]; char detail[96]; double ms; } ev_t;
static ev_t g_ev[EV_MAX];
static int g_ev_n;
static uint64_t g_ev_seq;
static int g_health_fails[2];

static void on_term(int s) { (void)s; g_stop = 1; }

static void ev_add(int kind, const char *service, double ms, const char *fmt, ...)
{
    ev_t *e;
    va_list ap;
    if (g_ev_n >= EV_MAX) {
        memmove(&g_ev[0], &g_ev[1], sizeof g_ev[0] * (EV_MAX - 1));
        g_ev_n = EV_MAX - 1;
    }
    e = &g_ev[g_ev_n++];
    memset(e, 0, sizeof *e);
    e->seq = ++g_ev_seq;
    e->at_ns = ll_now_ns();
    e->kind = kind;
    e->ms = ms;
    snprintf(e->service, sizeof e->service, "%s", service ? service : "");
    va_start(ap, fmt);
    vsnprintf(e->detail, sizeof e->detail, fmt, ap);
    va_end(ap);
}

static int token_ok(const char *in)
{
    size_t a, b, i, n;
    unsigned diff;
    if (!g_fault_token_set || !g_fault_token[0] || !in)
        return 0;
    a = strlen(g_fault_token);
    b = strlen(in);
    n = a > b ? a : b;
    diff = (unsigned)(a ^ b);
    for (i = 0; i < n; i++)
        diff |= (unsigned)((i < a ? (unsigned char)g_fault_token[i] : 0) ^
                           (i < b ? (unsigned char)in[i] : 0));
    return diff == 0;
}

static int spawn_child(child_t *c)
{
    posix_spawnattr_t attr;
    int rc;
    posix_spawnattr_init(&attr);
    rc = posix_spawnp(&c->pid, c->argv[0], NULL, &attr, c->argv, environ);
    posix_spawnattr_destroy(&attr);
    if (rc != 0) {
        fprintf(stderr, "supervisor: spawn %s failed: %s\n", c->name, strerror(rc));
        c->pid = 0;
        return -1;
    }
    c->state = ST_STARTING;
    c->started_ns = ll_now_ns();
    if (c->restarts > 0)
        ev_add(EV_PROCESS_RESTARTED, c->name, 0.0, "pid %d, restart #%d", (int)c->pid, c->restarts);
    fprintf(stderr, "supervisor: started %s pid=%d\n", c->name, (int)c->pid);
    return 0;
}

static int tcp_ready(int port)
{
    struct sockaddr_in a;
    int s = socket(AF_INET, SOCK_STREAM, 0), ok;
    if (s < 0) return 0;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons((unsigned short)port);
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    ok = connect(s, (struct sockaddr *)&a, sizeof a) == 0;
    close(s);
    return ok;
}

static int is_ready(child_t *c)
{
    if (c->ready_name) {
        int k = name_open(c->ready_name, 0);
        if (k < 0) return 0;
        name_close(k);
        return 1;
    }
    if (c->ready_path)
        return access(c->ready_path, F_OK) == 0;
    if (c->ready_port)
        return tcp_ready(c->ready_port);
    return 1;
}

static void on_death(pid_t pid)
{
    int i;
    for (i = 0; i < NCHILD; i++) {
        child_t *c = &g_c[i];
        uint64_t now = ll_now_ns();
        if (!c->enabled || c->pid != pid) continue;
        if (c->state == ST_UP && now - c->started_ns > 10ull * 1000000000ull)
            c->fails = 0;                           /* it was stable: forgive earlier crashes */
        c->state = ST_DOWN;
        c->pid = 0;
        c->died_ns = now;
        c->restarts++;
        ev_add(EV_FAULT_DETECTED, c->name, 0.0, "process exit detected by reaper");
        if (++c->fails > 20) {
            c->state = ST_GIVEN_UP;
            ev_add(EV_GIVEN_UP, c->name, 0.0, "restart limit exceeded");
            return;
        }
        {
            uint64_t d = 20ull << (c->fails > 7 ? 7 : c->fails - 1);   /* 20ms, 40ms, ... capped */
            if (d > 2000) d = 2000;
            c->restart_at_ns = now + d * 1000000ull;
            ev_add(EV_RESTART_SCHEDULED, c->name, 0.0, "backoff %.0f ms", (double)d);
        }
        fprintf(stderr, "supervisor: %s died; restart #%d scheduled\n", c->name, c->restarts);
        return;
    }
}

static void on_poll(void)
{
    uint64_t now = ll_now_ns();
    int i;
    for (i = 0; i < NCHILD; i++) {
        child_t *c = &g_c[i];
        if (!c->enabled) continue;
        if (c->state == ST_DOWN && now >= c->restart_at_ns)
            spawn_child(c);
        else if (c->state == ST_STARTING && is_ready(c)) {
            c->state = ST_UP;
            if (c->died_ns) {
                double ms = (double)(now - c->died_ns) / 1e6;
                c->last_recovery_ms = ms;
                c->sum_recovery_ms += ms;
                c->recoveries++;
                if (ms > c->max_recovery_ms) c->max_recovery_ms = ms;
                ev_add(EV_RECOVERY_DONE, c->name, ms, "process ready after %.1f ms", ms);
                fprintf(stderr, "supervisor: %s recovered in %.1f ms\n", c->name, ms);
            }
        }
    }
}

static void *reaper(void *arg)
{
    (void)arg;
    for (;;) {
        int st;
        pid_t p = waitpid(-1, &st, 0);
        if (p > 0)
            MsgSendPulse(g_selfcoid, SIGEV_PULSE_PRIO_INHERIT, LL_PULSE_CHILD_DIED, (int)p);
        else
            usleep(20000);   /* no children yet */
    }
    return NULL;
}

static child_t *find(const char *n)
{
    int i;
    for (i = 0; i < NCHILD; i++)
        if (g_c[i].enabled && strcmp(g_c[i].name, n) == 0) return &g_c[i];
    return NULL;
}

static void status_json(ll_rep_t *rep)
{
    char *p = rep->data;
    size_t cap = sizeof rep->data, n = 0;
    int i, first = 1;
#define APP(...) do { if (n < cap) n += (size_t)snprintf(p + n, cap - n, __VA_ARGS__); } while (0)
    APP("{\"service\":\"supervisor\",\"platform\":\"%s\",\"pid\":%d,\"priority\":%d,\"rt_priority_applied\":%s,"
        "\"uptime_s\":%.1f,\"faults_enabled\":%s,\"fault_token_required\":%s,\"health_fails\":[%d,%d],\"children\":[",
        ll_platform(), (int)getpid(), ll_rt_current_priority(), g_rt_applied ? "true" : "false",
        (double)(ll_now_ns() - g_boot_ns) / 1e9,
        g_faults_enabled ? "true" : "false", g_fault_token_set ? "true" : "false",
        g_health_fails[0], g_health_fails[1]);
    for (i = 0; i < NCHILD; i++) {
        child_t *c = &g_c[i];
        if (!c->enabled) continue;
        APP("%s{\"name\":\"%s\",\"pid\":%d,\"state\":\"%s\",\"restarts\":%d,\"stall_kills\":%d,"
            "\"last_recovery_ms\":%.1f,\"max_recovery_ms\":%.1f,\"avg_recovery_ms\":%.1f}",
            first ? "" : ",", c->name, (int)c->pid, ST_NAME[c->state], c->restarts, c->stall_kills,
            c->last_recovery_ms, c->max_recovery_ms, c->recoveries ? c->sum_recovery_ms / c->recoveries : 0.0);
        first = 0;
    }
    APP("]}");
#undef APP
    rep->len = (uint32_t)(n < cap ? n : cap - 1);
}

/* The recovery timeline is made only of events this supervisor actually observed.
 * age_ms is computed against the same clock at call time, so a host can place
 * each event on its wall clock without assuming a shared monotonic epoch. */
static void events_json(ll_rep_t *rep)
{
    char *p = rep->data, esc[160];
    size_t cap = sizeof rep->data, n = 0;
    uint64_t now = ll_now_ns();
    int i;
#define APP(...) do { if (n < cap) n += (size_t)snprintf(p + n, cap - n, __VA_ARGS__); } while (0)
    APP("{\"service\":\"supervisor\",\"platform\":\"%s\",\"now_ms\":%.1f,\"events\":[",
        ll_platform(), (double)(now - g_boot_ns) / 1e6);
    for (i = 0; i < g_ev_n; i++) {
        ev_t *e = &g_ev[i];
        ll_json_escape(esc, sizeof esc, e->detail);
        APP("%s{\"seq\":%llu,\"age_ms\":%.1f,\"kind\":\"%s\",\"service\":\"%s\",\"detail\":\"%s\",\"ms\":%.1f}",
            i ? "," : "", (unsigned long long)e->seq,
            (double)(now - e->at_ns) / 1e6,
            EV_NAME[e->kind], e->service, esc, e->ms);
    }
    APP("]}");
#undef APP
    rep->len = (uint32_t)(n < cap ? n : cap - 1);
}

static void fault_command(ll_req_t *rq, ll_rep_t *rep)
{
    child_t *c;
    const char *target;
    int sig = SIGKILL;
    uint64_t now;

    rq->key[LL_KEY_MAX - 1] = 0;
    rq->auth[LL_AUTH_MAX - 1] = 0;
    if (!g_faults_enabled) { rep->status = EPERM; return; }
    if (!token_ok(rq->auth)) { rep->status = EACCES; return; }
    now = ll_now_ns();
    target = rq->key;
    if (!strcmp(rq->key, "engine_hang")) { target = "engine"; sig = SIGSTOP; }
    else if (!strcmp(rq->key, "bus_hang")) { target = "bus"; sig = SIGSTOP; }
    else if (!strcmp(rq->key, "governor_hang")) { target = "governor"; sig = SIGSTOP; }
    else if (strcmp(rq->key, "engine") && strcmp(rq->key, "bus") &&
             strcmp(rq->key, "governor") && strcmp(rq->key, "rm")) {
        rep->status = EINVAL;
        return;
    }
    c = find(target);
    if (!c || c->pid <= 0) { rep->status = ESRCH; return; }
    { int ci = (int)(c - g_c);
      if (ci >= 0 && ci < NCHILD && g_last_fault_ns[ci] && now - g_last_fault_ns[ci] < 2000000000ull) {
          rep->status = EBUSY; return;
      }
      if (ci >= 0 && ci < NCHILD) g_last_fault_ns[ci] = now; }
    if (kill(c->pid, sig) != 0) { rep->status = errno; return; }
    ev_add(EV_FAULT_INJECTED, target, 0.0, "%s sent by authenticated demo control",
           sig == SIGSTOP ? "SIGSTOP" : "SIGKILL");
    rep->i0 = c->pid;
}

static void *health(void *arg)
{
    (void)arg;
    ll_rt_setup(30, 0);
    while (!g_stop) {
        int i;
        usleep(1000000);
        for (i = 0; i < 2; i++) {                 /* 0 = bus, 1 = governor (g_c order) */
            child_t *c = &g_c[i];
            if (!c->enabled || c->state != ST_UP || c->pid <= 0) { g_health_fails[i] = 0; continue; }
            { int hrc = llc_ping(i == 0 ? LLC_BUS : LLC_GOV, NULL);
              if (hrc != 0 && g_health_fails[i] == 2)
                  fprintf(stderr, "supervisor: %s missed 3 IPC health checks\n", c->name);
              if (hrc == 0) { g_health_fails[i] = 0; continue; } }
            if (++g_health_fails[i] >= 3) {
                g_health_fails[i] = 0;
                ev_add(EV_HEALTH, c->name, 0.0, "3 consecutive IPC timeouts while state=up");
                MsgSendPulse(g_selfcoid, SIGEV_PULSE_PRIO_INHERIT, LL_PULSE_UNRESPONSIVE, i);
            }
        }
    }
    return NULL;
}

static void handle_msg(int rcvid, ll_req_t *rq)
{
    static ll_rep_t rep;
    memset(&rep, 0, offsetof(ll_rep_t, data));
    rep.data[0] = 0;
    if (rq->version != LL_PROTO_VERSION) rep.status = EPROTO;
    else if (rq->type == LL_MSG_PING) rep.u0 = ll_now_ns();
    else if (rq->type == LL_MSG_SUP_STATUS) status_json(&rep);
    else if (rq->type == LL_MSG_SUP_EVENTS) events_json(&rep);
    else if (rq->type == LL_MSG_SUP_KILL) fault_command(rq, &rep);
    else rep.status = ENOSYS;
    MsgReply(rcvid, 0, &rep, offsetof(ll_rep_t, data) + rep.len + 1);
}

int main(int argc, char **argv)
{
    static union { uint16_t type; struct _pulse pulse; ll_req_t req; } r;
    name_attach_t *att;
    struct sigevent ev;
    struct itimerspec it;
    timer_t tid;
    pthread_t th, hth;
    struct _msg_info info;
    int rcvid, opt, i, with_engine = 1, with_rm = 1;
    char path[512];
    struct sigaction sa;

    while ((opt = getopt(argc, argv, "b:a:P:H:p:eRF")) != -1) {
        if (opt == 'b') snprintf(g_bindir, sizeof g_bindir, "%s", optarg);
        else if (opt == 'a') snprintf(g_appdir, sizeof g_appdir, "%s", optarg);
        else if (opt == 'P') snprintf(g_python, sizeof g_python, "%s", optarg);
        else if (opt == 'H') snprintf(g_host, sizeof g_host, "%s", optarg);
        else if (opt == 'p') g_port = atoi(optarg);
        else if (opt == 'e') with_engine = 0;
        else if (opt == 'R') with_rm = 0;
        else if (opt == 'F') g_faults_enabled = 1;
    }
    g_boot_ns = ll_now_ns();
    if (g_faults_enabled) {
        const char *tok = getenv("LIFELINE_FAULT_TOKEN");
        if (tok && *tok) {
            snprintf(g_fault_token, sizeof g_fault_token, "%s", tok);
            g_fault_token_set = 1;
            setenv("LIFELINE_QNX_FAULTS", "1", 1);
        } else {
            g_faults_enabled = 0;
            unsetenv("LIFELINE_QNX_FAULTS");
            fprintf(stderr, "supervisor: fault injection disabled (-F requires LIFELINE_FAULT_TOKEN)\n");
        }
    }
    ev_add(EV_STARTED, "supervisor", 0.0, "platform %s, faults %s", ll_platform(),
           g_faults_enabled ? "armed with token" : "disabled");

    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_term;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    g_rt_applied = ll_rt_setup(g_prio, 1);
    att = name_attach(NULL, LL_NAME_SUP, 0);
    if (!att) { perror("supervisor: name_attach"); return 1; }
    g_selfcoid = ConnectAttach(ND_LOCAL_NODE, 0, att->chid, _NTO_SIDE_CHANNEL, 0);

    snprintf(path, sizeof path, "%s/ll_bus", g_bindir);
    g_c[0] = (child_t){ .name = "bus", .ready_name = LL_NAME_BUS, .enabled = 1 };
    g_c[0].argv[0] = strdup(path);
    snprintf(path, sizeof path, "%s/ll_governor", g_bindir);
    g_c[1] = (child_t){ .name = "governor", .ready_name = LL_NAME_GOV, .enabled = 1 };
    g_c[1].argv[0] = strdup(path);
    snprintf(path, sizeof path, "%s/ll_rm", g_bindir);
    g_c[2] = (child_t){ .name = "rm", .ready_path = "/dev/lifeline/status", .enabled = with_rm };
    g_c[2].argv[0] = strdup(path);
    g_c[3] = (child_t){ .name = "engine", .ready_port = g_port, .enabled = with_engine };
    g_c[3].argv[0] = strdup(g_python);
    snprintf(path, sizeof path, "%s/run.py", g_appdir);
    g_c[3].argv[1] = strdup(path);
    setenv("LIFELINE_QNX", "1", 1);
    snprintf(path, sizeof path, "%s/libllclient.so", g_bindir);
    setenv("LIFELINE_QNX_LIB", path, 1);
    setenv("HOST", g_host, 1);
    snprintf(path, sizeof path, "%d", g_port);
    setenv("PORT", path, 1);

    pthread_create(&th, NULL, reaper, NULL);
    SIGEV_PULSE_INIT(&ev, g_selfcoid, SIGEV_PULSE_PRIO_INHERIT, LL_PULSE_POLL, 0);
    timer_create(CLOCK_MONOTONIC, &ev, &tid);
    it.it_value.tv_sec = 0;
    it.it_value.tv_nsec = (long)g_poll_ms * 1000000L;
    it.it_interval = it.it_value;
    timer_settime(tid, 0, &it, NULL);

    ll_drop_abilities(1);   /* the supervisor keeps spawn; it gives up physical memory access */
    fprintf(stderr, "supervisor: up platform=%s prio=%d rt_applied=%d\n", ll_platform(), ll_rt_current_priority(), g_rt_applied);

    for (i = 0; i < NCHILD; i++)
        if (g_c[i].enabled) spawn_child(&g_c[i]);
    pthread_create(&hth, NULL, health, NULL);

    while (!g_stop) {
        rcvid = MsgReceive(att->chid, &r, sizeof r, &info);
        if (rcvid == -1) {
            if (errno == EINTR) continue;
            break;
        }
        if (rcvid == 0) {
            switch (r.pulse.code) {
            case LL_PULSE_POLL:        on_poll(); break;
            case LL_PULSE_CHILD_DIED:  on_death((pid_t)r.pulse.value.sival_int); break;
            case LL_PULSE_STALLED: {
                child_t *c = &g_c[3];
                if (c->enabled && c->pid > 0 && (int)c->pid == r.pulse.value.sival_int) {
                    fprintf(stderr, "supervisor: governor reports engine pid %d stalled; killing\n", (int)c->pid);
                    c->stall_kills++;
                    ev_add(EV_WATCHDOG, "engine", 0.0, "governor watchdog expired; SIGKILL ordered");
                    if (kill(c->pid, SIGKILL) != 0)
                        fprintf(stderr, "supervisor: watchdog kill pid %d failed: %s\n", (int)c->pid, strerror(errno));
                    else
                        fprintf(stderr, "supervisor: watchdog kill pid %d sent\n", (int)c->pid);

                }
                break;
            }
            case LL_PULSE_UNRESPONSIVE: {
                int idx = r.pulse.value.sival_int;
                if (idx >= 0 && idx < 2) {
                    child_t *c = &g_c[idx];
                    if (c->enabled && c->pid > 0 && c->state == ST_UP) {
                        fprintf(stderr, "supervisor: %s unresponsive to IPC; killing pid %d\n", c->name, (int)c->pid);
                        kill(c->pid, SIGKILL);
                    }
                }
                break;
            }
            case _PULSE_CODE_DISCONNECT: ConnectDetach(r.pulse.scoid); break;
            case _PULSE_CODE_UNBLOCK:    MsgError(r.pulse.value.sival_int, EINTR); break;
            default: break;
            }
            continue;
        }
        handle_msg(rcvid, &r.req);
    }
    for (i = NCHILD - 1; i >= 0; i--)
        if (g_c[i].enabled && g_c[i].pid > 0) kill(g_c[i].pid, SIGTERM);
    usleep(200000);
    for (i = 0; i < NCHILD; i++)
        if (g_c[i].enabled && g_c[i].pid > 0) kill(g_c[i].pid, SIGKILL);
    name_detach(att, 0);
    return 0;
}
