/* Step 2 - periodic timer delivered as a PULSE; measure release jitter.
 * Build: qcc -Vgcc_ntox86_64 -o step2_timer step2_timer.c ; run as root for SCHED_FIFO. */
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/neutrino.h>
#include <sys/netmgr.h>
#include <time.h>

static uint64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec; }

int main(void)
{
    struct sched_param sp = { .sched_priority = 50 };
    struct sigevent ev;
    struct itimerspec it;
    timer_t tid;
    union { struct _pulse pulse; char raw[64]; } r;
    uint64_t period = 1000000ull, next, worst = 0, sum = 0;      /* 1 ms */
    int chid = ChannelCreate(0), coid = ConnectAttach(ND_LOCAL_NODE, 0, chid, _NTO_SIDE_CHANNEL, 0), i, n = 2000;

    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) != 0) puts("note: running without SCHED_FIFO (need root)");
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    timer_create(CLOCK_MONOTONIC, &ev, &tid);
    it.it_value.tv_sec = 0; it.it_value.tv_nsec = (long)period; it.it_interval = it.it_value;
    next = now_ns() + period;
    timer_settime(tid, 0, &it, NULL);
    for (i = 0; i < n; i++) {
        uint64_t t, j;
        MsgReceive(chid, &r, sizeof r, NULL);                    /* blocks until the timer pulse */
        t = now_ns();
        j = t > next ? t - next : next - t;
        sum += j; if (j > worst) worst = j;
        next += period;
    }
    printf("%d ticks at 1 kHz: mean jitter %.1f us, worst %.1f us\n", n, sum / (double)n / 1e3, worst / 1e3);
    return 0;
}
