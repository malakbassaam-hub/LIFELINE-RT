/* ll_rm_core.h - portable core of the /dev/lifeline resource manager.
 * The QNX-specific glue (resmgr/iofunc) lives in ll_rm.c; everything here is
 * plain C so it can be unit-tested on a host. */
#ifndef LL_RM_CORE_H
#define LL_RM_CORE_H
#include <stddef.h>

/* Combined supervisor/governor/bus status as JSON + newline. Returns bytes. */
size_t rm_render_status(char *buf, size_t cap);
/* Last `tail` journal entries, one JSON-ish line each. Returns bytes. */
size_t rm_render_journal(char *buf, size_t cap, int tail);
/* Forward one operator/field report to the decision engine over loopback HTTP.
 * `text` may start with "<source_class>:" (official|field_team|facility|operator|citizen|unverified).
 * Returns 0 on success, else a negative errno and a message in err. */
int rm_ingest(const char *text, size_t len, const char *host, int port, const char *session, char *err, size_t errcap);
/* Validate the session id accepted by the engine (1-64 of [A-Za-z0-9_-]). */
int rm_session_ok(const char *sid);
/* Validate the engine host literal used in the ingest HTTP request. */
int rm_host_ok(const char *host);
/* Parse helper exposed for tests. Returns 1 if cls was recognised. */
int rm_split_class(const char *text, char *cls, size_t clscap, const char **rest);
#endif
