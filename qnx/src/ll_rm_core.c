/* ll_rm_core.c - portable logic behind /dev/lifeline/{status,journal,ingest}. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#include "llclient.h"
#include "ll_rm_core.h"

int rm_session_ok(const char *sid)
{
    size_t i, n;
    if (!sid) return 0;
    n = strlen(sid);
    if (n == 0 || n > 64) return 0;
    for (i = 0; i < n; i++) {
        unsigned char ch = (unsigned char)sid[i];
        if (!(isalnum(ch) || ch == '_' || ch == '-')) return 0;
    }
    return 1;
}

int rm_host_ok(const char *host)
{
    size_t i, n;
    if (!host) return 0;
    n = strlen(host);
    if (n == 0 || n > 63) return 0;
    for (i = 0; i < n; i++) {
        unsigned char ch = (unsigned char)host[i];
        if (!(isalnum(ch) || ch == '.' || ch == '-')) return 0;
    }
    return 1;
}

size_t rm_render_status(char *buf, size_t cap)
{
    int n = llc_status_json(buf, cap > 2 ? cap - 2 : 0);
    if (n < 0) n = 0;
    if ((size_t)n + 2 > cap) n = (int)cap - 2;
    buf[n++] = '\n';
    buf[n] = 0;
    return (size_t)n;
}

size_t rm_render_journal(char *buf, size_t cap, int tail)
{
    int count = llc_journal_count(), i, from;
    size_t w = 0;
    static char data[LL_DATA_MAX];
    char sid[LL_KEY_MAX], head[LL_HEAD_MAX];
    if (count < 0)
        return (size_t)snprintf(buf, cap, "{\"error\":\"bus unavailable (%d)\"}\n", count);
    from = count > tail ? count - tail : 0;
    for (i = from; i < count && w + 64 < cap; i++) {
        int len = llc_journal_get(i, sid, sizeof sid, head, sizeof head, data, sizeof data);
        if (len < 0) continue;
        w += (size_t)snprintf(buf + w, cap - w, "%d\t%s\t%.12s\t%.200s\n", i, sid, head, data);
    }
    if (w == 0) w = (size_t)snprintf(buf, cap, "(journal empty)\n");
    return w;
}

static const char *const CLASSES[] = { "official", "field_team", "facility", "operator", "citizen", "unverified" };

int rm_split_class(const char *text, char *cls, size_t clscap, const char **rest)
{
    const char *colon = strchr(text, ':');
    size_t i;
    if (colon && (size_t)(colon - text) < clscap) {
        for (i = 0; i < sizeof CLASSES / sizeof *CLASSES; i++) {
            if (strlen(CLASSES[i]) == (size_t)(colon - text) && strncmp(text, CLASSES[i], (size_t)(colon - text)) == 0) {
                snprintf(cls, clscap, "%s", CLASSES[i]);
                *rest = colon + 1;
                while (**rest == ' ') (*rest)++;
                return 1;
            }
        }
    }
    snprintf(cls, clscap, "operator");
    *rest = text;
    return 0;
}

int rm_ingest(const char *text, size_t len, const char *host, int port, const char *session, char *err, size_t errcap)
{
    char clean[2100], cls[32], esc[4300], body[4600], req[5200], resp[256];
    const char *rest;
    struct sockaddr_in a;
    struct timeval tv = { 3, 0 };
    int s, n;
    size_t cl;

    if (!rm_session_ok(session)) { snprintf(err, errcap, "invalid session id"); return -EINVAL; }
    if (!rm_host_ok(host)) { snprintf(err, errcap, "invalid engine host"); return -EINVAL; }
    if (port < 1 || port > 65535) { snprintf(err, errcap, "invalid engine port"); return -EINVAL; }
    if (len >= sizeof clean) len = sizeof clean - 1;
    memcpy(clean, text, len);
    clean[len] = 0;
    while (len && (clean[len - 1] == '\n' || clean[len - 1] == '\r')) clean[--len] = 0;
    if (!len) { snprintf(err, errcap, "empty report"); return -EINVAL; }
    rm_split_class(clean, cls, sizeof cls, &rest);
    ll_json_escape(esc, sizeof esc, rest);
    n = snprintf(body, sizeof body, "{\"kind\":\"report\",\"text\":\"%s\",\"source_id\":\"qnx-rm\",\"source_class\":\"%s\"}", esc, cls);
    if (n < 0 || (size_t)n >= sizeof body) { snprintf(err, errcap, "report too large"); return -EMSGSIZE; }
    cl = (size_t)n;
    n = snprintf(req, sizeof req,
                 "POST /api/control HTTP/1.1\r\nHost: %s\r\nX-Session: %s\r\nContent-Type: application/json\r\n"
                 "Content-Length: %zu\r\nConnection: close\r\n\r\n%s", host, session, cl, body);
    if (n < 0 || (size_t)n >= sizeof req) { snprintf(err, errcap, "request too large"); return -EMSGSIZE; }
    s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) { snprintf(err, errcap, "socket: %s", strerror(errno)); return -errno; }
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons((unsigned short)port);
    if (inet_pton(AF_INET, host, &a.sin_addr) != 1) {
        snprintf(err, errcap, "invalid engine address");
        close(s);
        return -EINVAL;
    }
    {
        int fl = fcntl(s, F_GETFL, 0), rc;
        struct pollfd p;
        if (fl >= 0) fcntl(s, F_SETFL, fl | O_NONBLOCK);
        rc = connect(s, (struct sockaddr *)&a, sizeof a);
        if (rc != 0 && errno == EINPROGRESS) {
            p.fd = s; p.events = POLLOUT; p.revents = 0;
            do rc = poll(&p, 1, 3000); while (rc < 0 && errno == EINTR);
            if (rc == 0) rc = -ETIMEDOUT;
            else if (rc > 0) {
                int soerr = 0; socklen_t sl = sizeof soerr;
                if (getsockopt(s, SOL_SOCKET, SO_ERROR, &soerr, &sl) != 0) rc = -errno;
                else rc = soerr ? -soerr : 0;
            } else rc = -errno;
        } else if (rc != 0) rc = -errno;
        if (fl >= 0) fcntl(s, F_SETFL, fl);
        if (rc != 0) {
            snprintf(err, errcap, "engine unreachable: %s", strerror(-rc));
            close(s);
            return rc < 0 ? rc : -ECONNREFUSED;
        }
    }
    {
        size_t off = 0, need = (size_t)n;
        while (off < need) {
            ssize_t k = send(s, req + off, need - off, 0);
            if (k < 0 && errno == EINTR) continue;
            if (k <= 0) { snprintf(err, errcap, "write failed: %s", strerror(errno)); close(s); return -EIO; }
            off += (size_t)k;
        }
    }
    {
        size_t got = 0;
        for (;;) {
            ssize_t k;
            if (got >= sizeof resp - 1) break;
            k = read(s, resp + got, sizeof resp - 1 - got);
            if (k > 0) { got += (size_t)k; continue; }
            if (k < 0 && errno == EINTR) continue;
            break;
        }
        close(s);
        if (got == 0) { snprintf(err, errcap, "no response from engine"); return -EIO; }
        resp[got] = 0;
    }
    {
        char *sp = strchr(resp, 32);
        int code = sp ? atoi(sp + 1) : 0;
        if (code != 200) {
            snprintf(err, errcap, "engine rejected report (HTTP %d)", code);
            return -EINVAL;
        }
    }
    err[0] = 0;
    return 0;
}
