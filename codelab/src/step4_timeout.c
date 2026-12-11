/* Step 4 - bound a blocking IPC with a kernel timeout (TimerTimeout). A caller must never hang on a wedged server.
 * Build: qcc -Vgcc_ntox86_64 -o step4 step4_timeout.c */
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/netmgr.h>
#include <time.h>

static void *mute(void *a)
{
    char buf[16]; MsgReceive(*(int *)a, buf, sizeof buf, NULL);   /* receives, never replies */
    sleep(2); return NULL;
}
int main(void)
{
    int chid = ChannelCreate(0), coid = ConnectAttach(ND_LOCAL_NODE, 0, chid, _NTO_SIDE_CHANNEL, 0);
    pthread_t t; uint64_t to; char rep[4]; struct timespec a, b;
    pthread_create(&t, NULL, mute, &chid);
    usleep(10000);
    clock_gettime(CLOCK_MONOTONIC, &a);
    /* QNX ntime here is a RELATIVE interval; add TIMER_ABSTIME only for an absolute deadline. */
    to = 100ull * 1000000ull;
    TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &to, NULL);  /* applies to the NEXT blocking call */
    if (MsgSend(coid, "x", 1, rep, sizeof rep) == -1 && errno == ETIMEDOUT) {
        clock_gettime(CLOCK_MONOTONIC, &b);
        printf("MsgSend gave up after %.1f ms (asked for 100)\n", (b.tv_sec - a.tv_sec) * 1e3 + (b.tv_nsec - a.tv_nsec) / 1e6);
    }
    pthread_join(t, NULL);
    return 0;
}
