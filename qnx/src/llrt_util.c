/* llrt_util.c - helpers shared by every LIFELINE-QNX binary. */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <sched.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/neutrino.h>   /* real on QNX; host/include/sys/neutrino.h under LL_HOST_MOCK */
#include <sys/procmgr.h>

#include "llrt.h"

const char *ll_platform(void)
{
#if defined(__QNXNTO__) && !defined(LL_HOST_MOCK)
    return "QNX";
#else
    return "HOST-MOCK";
#endif
}

/* QNX TimerTimeout() takes a RELATIVE timeout in nanoseconds unless
 * TIMER_ABSTIME is set. Keep this relative; callers pass it directly. */
uint64_t ll_timeout_after_ns(uint64_t after_ns)
{
    return after_ns;
}

int ll_rt_current_priority(void)
{
    struct sched_param sp;
    int pol;
    if (pthread_getschedparam(pthread_self(), &pol, &sp) != 0)
        return -1;
    return sp.sched_priority;
}

int ll_rt_current_policy(void)
{
    struct sched_param sp;
    int pol = -1;
    pthread_getschedparam(pthread_self(), &pol, &sp);
    return pol;
}

/* Priority is applied with SCHED_FIFO (QNX: fixed-priority, run-to-block).
 * Failure (e.g. missing the PROCMGR_AID_SCHEDULE ability or not root) is
 * reported, never hidden, and never fatal. */
int ll_rt_setup(int priority, int lock_memory)
{
    struct sched_param sp;
    int applied = 0;

    memset(&sp, 0, sizeof sp);
    sp.sched_priority = priority;
    #if !defined(LL_HOST_MOCK)
    if (priority > 0 && pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) == 0)
        applied = 1;
#else
    (void)priority;   /* the host test double does not model the scheduler */
#endif
#if !defined(LL_HOST_MOCK)
    if (lock_memory)
        (void)mlockall(MCL_CURRENT | MCL_FUTURE); /* best effort: no page faults on the hot path */
#else
    (void)lock_memory;   /* the host test double does not model memory locking */
#endif
    return applied;
}

/* QNX 8.0 security policy: a service gives up what it does not need, then
 * locks the decision (PROCMGR_AOP_LOCK) so it cannot be re-enabled even if the
 * process is later compromised. Compiled only when LL_USE_ABILITIES is set so
 * a toolchain without these symbols can still build (see scripts/build_qnx.sh). */
int ll_drop_abilities(int keep_spawn)
{
#if defined(LL_USE_ABILITIES)
    int rc;
    if (keep_spawn) {
        rc = procmgr_ability(0,
            PROCMGR_ADN_ROOT    | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AID_MEM_PHYS,
            PROCMGR_ADN_NONROOT | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AID_MEM_PHYS,
            PROCMGR_AID_EOL);
    } else {
        rc = procmgr_ability(0,
            PROCMGR_ADN_ROOT    | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AID_MEM_PHYS,
            PROCMGR_ADN_NONROOT | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AID_MEM_PHYS,
            PROCMGR_ADN_ROOT    | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AID_SPAWN,
            PROCMGR_ADN_NONROOT | PROCMGR_AOP_DENY | PROCMGR_AOP_LOCK | PROCMGR_AID_SPAWN,
            PROCMGR_AID_EOL);
    }
    return rc == EOK ? 0 : rc;
#else
    (void)keep_spawn;
    return -1;
#endif
}

size_t ll_json_escape(char *dst, size_t cap, const char *src)
{
    size_t n = 0;
    if (!cap)
        return 0;
    for (; src && *src && n + 7 < cap; src++) {
        unsigned char c = (unsigned char)*src;
        if (c == '"' || c == '\\') { dst[n++] = '\\'; dst[n++] = (char)c; }
        else if (c == '\n') { dst[n++] = '\\'; dst[n++] = 'n'; }
        else if (c == '\r') { dst[n++] = '\\'; dst[n++] = 'r'; }
        else if (c == '\t') { dst[n++] = '\\'; dst[n++] = 't'; }
        else if (c < 0x20) { n += (size_t)snprintf(dst + n, cap - n, "\\u%04x", c); }
        else dst[n++] = (char)c;
    }
    dst[n] = 0;
    return n;
}

void ll_hist_init(ll_hist_t *h)
{
    memset(h, 0, sizeof *h);
    h->min_ns = UINT64_MAX;
}

void ll_hist_add(ll_hist_t *h, uint64_t ns)
{
    uint64_t us = ns / 1000;
    h->count++;
    h->sum_ns += ns;
    if (ns > h->max_ns) h->max_ns = ns;
    if (ns < h->min_ns) h->min_ns = ns;
    h->b[us >= LL_HIST_BUCKETS ? LL_HIST_BUCKETS - 1 : us]++;
}

uint64_t ll_hist_pct_ns(const ll_hist_t *h, double pct)
{
    uint64_t want, seen = 0;
    int i;
    if (!h->count)
        return 0;
    want = (uint64_t)((double)h->count * pct / 100.0);
    if (want == 0) want = 1;
    for (i = 0; i < LL_HIST_BUCKETS; i++) {
        seen += h->b[i];
        if (seen >= want)
            return (uint64_t)i * 1000ull + 999ull;
    }
    return h->max_ns;
}
