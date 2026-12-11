/* llclient.h - public client API (C and Python ctypes). All calls return 0 on
 * success or a negative errno; none ever blocks longer than LL_CALL_TIMEOUT_MS
 * (QNX kernel timeout on the reply-blocked state, TimerTimeout()). */
#ifndef LLCLIENT_H
#define LLCLIENT_H
#include <stddef.h>
#include <stdint.h>
#include "llrt.h"

#define LL_CALL_TIMEOUT_MS 250

#ifdef __cplusplus
extern "C" {
#endif
enum { LLC_GOV = 0, LLC_BUS = 1, LLC_SUP = 2, LLC_N = 3 };

int llc_connect(void);                         /* bitmask of services reachable: 1=gov 2=bus 4=sup */
void llc_close(void);
int llc_call(int svc, ll_req_t *rq, ll_rep_t *rp);   /* generic, with reconnect + kernel timeout */

int llc_ping(int svc, uint64_t *rtt_ns);
int llc_heartbeat(uint64_t pid);
int llc_stage_begin(const char *name, uint64_t budget_us, uint64_t *token);
int llc_stage_end(uint64_t token, uint64_t *elapsed_us, int *missed);
int llc_journal_append(const char *sid, const char *data, uint32_t len, const char *head, int is_reset, uint64_t *seq, int *count);
int llc_journal_clear(void);                   /* resync: empty the bus journal */
int llc_journal_count(void);                   /* >=0 entries, or negative errno */
int llc_journal_get(int idx, char *sid, size_t sidsz, char *head, size_t headsz, char *data, size_t datasz);
int llc_status_json(char *buf, size_t n);      /* {"gov":{..},"bus":{..},"sup":{..}} */
int llc_service_json(int svc, char *buf, size_t n);
void llc_set_fault_token(const char *token);      /* demo fault-injection authorization */
int llc_sup_kill(const char *service);         /* fault injection (needs -F + token) */
int llc_sup_events(char *buf, size_t n);       /* supervisor recovery timeline (JSON) */
const char *llc_platform(void);
#ifdef __cplusplus
}
#endif
#endif
