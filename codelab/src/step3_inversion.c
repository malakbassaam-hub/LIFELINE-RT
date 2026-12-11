/* Step 3 - priority inheritance vs priority inversion with native message passing.
 * A priority-45 client calls a priority-10 server while priority-20 threads hog every CPU.
 * Default channel: the server inherits 45 while serving the message -> prompt reply.
 * _NTO_CHF_FIXED_PRIORITY channel: the server stays at 10 -> starved by the hogs; this case is
 * opt-in because QNX 8.0 can block in MsgSend instead of returning the timer error.
 * WARNING: saturates all CPUs for ~3 s. Run as root on a QNX target. Build: qcc -Vgcc_ntox86_64 -o step3 step3_inversion.c */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/netmgr.h>
#include <time.h>

static volatile int stop;
static uint64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec; }

static pthread_t spawn(void *(*fn)(void *), void *a, int prio)
{
    pthread_t t; pthread_attr_t at; struct sched_param sp = { .sched_priority = prio };
    pthread_attr_init(&at);
    pthread_attr_setinheritsched(&at, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&at, SCHED_FIFO);
    pthread_attr_setschedparam(&at, &sp);
    if (pthread_create(&t, &at, fn, a) != 0) { puts("need root for SCHED_FIFO"); pthread_create(&t, NULL, fn, a); }
    return t;
}
static void *hog(void *a) { volatile unsigned long x = 0; (void)a; while (!stop) x++; return NULL; }
static void *server(void *a)
{
    int chid = *(int *)a; union { struct _pulse p; char raw[16]; } r;
    for (;;) { int id = MsgReceive(chid, &r, sizeof r, NULL); if (id > 0) MsgReply(id, EOK, "ok", 2); else if (id == 0 && r.p.code == 9) return NULL; }
}

static void trial(const char *label, unsigned flags)
{
    int chid = ChannelCreate(flags), coid = ConnectAttach(ND_LOCAL_NODE, 0, chid, _NTO_SIDE_CHANNEL, 0), i, ok = 0, ncpu = (int)sysconf(_SC_NPROCESSORS_ONLN);
    pthread_t srv, h[32]; uint64_t to, worst = 0; char rep[4];
    stop = 0;
    srv = spawn(server, &chid, 10);
    for (i = 0; i < ncpu && i < 32; i++) h[i] = spawn(hog, NULL, 20);
    usleep(20000);
    for (i = 0; i < 10; i++) {
        uint64_t t0 = now_ns();
        to = 100ull * 1000000ull;   /* relative interval; no TIMER_ABSTIME */
        TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &to, NULL);
        if (MsgSend(coid, "go", 2, rep, sizeof rep) != -1) { ok++; if (now_ns() - t0 > worst) worst = now_ns() - t0; }
    }
    stop = 1;
    for (i = 0; i < ncpu && i < 32; i++) pthread_join(h[i], NULL);
    MsgSendPulse(coid, SIGEV_PULSE_PRIO_INHERIT, 9, 0);
    pthread_join(srv, NULL);
    printf("%-28s %d/10 replies, worst %.0f us\n", label, ok, worst / 1e3);
}

int main(int argc, char **argv)
{
    (void)argv;
    struct sched_param sp = { .sched_priority = 45 };
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    trial("default (inherits)", 0);
#ifdef _NTO_CHF_FIXED_PRIORITY
    if (argc > 1) trial("FIXED_PRIORITY (inversion)", _NTO_CHF_FIXED_PRIORITY);
#endif
    return 0;
}
