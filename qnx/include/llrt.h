/*
 * llrt.h - LIFELINE-QNX real-time layer: wire protocol + shared helpers.
 *
 * Every service (supervisor, governor, bus, resource manager) and the client
 * library speak the same fixed-size native QNX message (MsgSend/MsgReceive/
 * MsgReply over a name_attach() channel). Fixed-size messages keep the
 * receive path allocation-free and bounded, which is what a deadline-aware
 * service needs.
 */
#ifndef LLRT_H
#define LLRT_H

#include <stdint.h>
#include <stddef.h>
#include <time.h>

#define LL_PROTO_VERSION 1

/* Names registered with name_attach(); visible under /dev/name/local/ on QNX. */
#define LL_NAME_SUP "lifeline_sup"
#define LL_NAME_GOV "lifeline_gov"
#define LL_NAME_BUS "lifeline_bus"

#define LL_DATA_MAX 4096
#define LL_KEY_MAX  64
#define LL_HEAD_MAX 72
#define LL_AUTH_MAX 96

/* Pulse codes (user range is _PULSE_CODE_MINAVAIL .. _PULSE_CODE_MAXAVAIL). */
#define LL_PULSE_TICK       (1)  /* governor: periodic timer pulse               */
#define LL_PULSE_CHILD_DIED (2)  /* supervisor: reaper thread -> main loop       */
#define LL_PULSE_RESTART    (3)  /* supervisor: backoff timer expired            */
#define LL_PULSE_POLL       (4)  /* supervisor: readiness polling timer          */
#define LL_PULSE_STALLED    (5)  /* governor -> supervisor: engine heartbeat lost; value = engine pid */
#define LL_PULSE_UNRESPONSIVE (6) /* supervisor health thread -> main: service index did not answer IPC */

/* Message types. */
enum ll_msg_type {
    LL_MSG_PING = 1,
    /* governor */
    LL_MSG_STAGE_BEGIN = 10,
    LL_MSG_STAGE_END,
    LL_MSG_HEARTBEAT,
    LL_MSG_GOV_STATUS,
    /* bus (journal) */
    LL_MSG_JOURNAL_APPEND = 20,
    LL_MSG_JOURNAL_COUNT,
    LL_MSG_JOURNAL_GET,
    LL_MSG_BUS_STATUS,
    /* supervisor */
    LL_MSG_SUP_STATUS = 40,
    LL_MSG_SUP_KILL,
    LL_MSG_SUP_EVENTS
};

typedef struct ll_req {
    uint16_t type;
    uint16_t version;
    int32_t  i0, i1;
    uint64_t u0, u1;
    uint32_t len;                 /* bytes used in data[] */
    char     key[LL_KEY_MAX];     /* session id / stage name / service name */
    char     head[LL_HEAD_MAX];   /* ledger head hash (hex) */
    char     auth[LL_AUTH_MAX];   /* fault-injection token (only for LL_MSG_SUP_KILL) */
    char     data[LL_DATA_MAX];
} ll_req_t;

typedef struct ll_rep {
    int32_t  status;              /* 0 = ok, else errno-style */
    int32_t  i0;
    uint64_t u0, u1;
    uint32_t len;
    char     key[LL_KEY_MAX];
    char     head[LL_HEAD_MAX];
    char     data[LL_DATA_MAX];
} ll_rep_t;

/* ------------------------------------------------------------------ time */
static inline uint64_t ll_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

/* ------------------------------------------------------- shared helpers
 * Implemented in llrt_util.c (links into every binary). */

/* Real-time setup: SCHED_FIFO priority (best effort), mlockall (best effort).
 * Returns 1 if the requested priority was actually applied, else 0. Never
 * fatal: the reason is recorded so evidence can state it honestly. */
int  ll_rt_setup(int priority, int lock_memory);
int  ll_rt_current_priority(void);
int  ll_rt_current_policy(void);
uint64_t ll_timeout_after_ns(uint64_t after_ns);

/* Drop capabilities that a service does not need (QNX 8.0 process abilities).
 * No-op on platforms without procmgr_ability(). Returns 0 on success. */
int  ll_drop_abilities(int keep_spawn);

/* Platform string for evidence: "QNX" (real) or "HOST-MOCK" (test double). */
const char *ll_platform(void);

/* Tiny JSON writer (no allocation): appends to buf; returns new length. */
size_t ll_json_escape(char *dst, size_t cap, const char *src);

/* Fixed-bucket latency histogram, 1 us buckets up to 2000 us, then overflow. */
#define LL_HIST_BUCKETS 2001
typedef struct ll_hist {
    uint64_t count, sum_ns, max_ns, min_ns;
    uint32_t b[LL_HIST_BUCKETS];
} ll_hist_t;
void     ll_hist_init(ll_hist_t *h);
void     ll_hist_add(ll_hist_t *h, uint64_t ns);
uint64_t ll_hist_pct_ns(const ll_hist_t *h, double pct);

#endif /* LLRT_H */
