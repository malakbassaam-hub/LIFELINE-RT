/*
 * ll_rm.c - /dev/lifeline resource manager (QNX native: resmgr + iofunc).
 *
 *   cat  /dev/lifeline/status            live supervisor + governor + bus telemetry (JSON)
 *   cat  /dev/lifeline/journal           tail of the action journal held by the bus
 *   echo "field_team: Road R3 impassable" > /dev/lifeline/ingest
 *                                        inject a report into the decision engine
 *
 * "Everything is a file" gives operators, shell scripts and other QNX
 * processes a zero-dependency interface to LIFELINE. The glue below is
 * deliberately thin; behaviour lives in ll_rm_core.c.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/neutrino.h>

#include "llclient.h"
#include "ll_rm_core.h"

enum { RES_STATUS, RES_JOURNAL, RES_INGEST };

typedef struct { iofunc_attr_t attr; int kind; } ll_attr_t;

static resmgr_connect_funcs_t g_connect;
static resmgr_io_funcs_t      g_io;
static ll_attr_t              g_attr[3];
static char g_host[64] = "127.0.0.1", g_session[64] = "default";
static int  g_port = 8000, g_prio = 20;

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb_)
{
    static char buf[8192];
    size_t total, nleft, nbytes;
    iofunc_ocb_t *ocb = (iofunc_ocb_t *)ocb_;
    int st = iofunc_read_verify(ctp, msg, ocb_, NULL);
    ll_attr_t *a = (ll_attr_t *)ocb->attr;

    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    if (a->kind == RES_STATUS) total = rm_render_status(buf, sizeof buf);
    else if (a->kind == RES_JOURNAL) total = rm_render_journal(buf, sizeof buf, 20);
    else return EBADF;

    if ((size_t)ocb->offset >= total) { _IO_SET_READ_NBYTES(ctp, 0); return _RESMGR_NPARTS(0); }
    nleft = total - (size_t)ocb->offset;
    nbytes = msg->i.nbytes < nleft ? msg->i.nbytes : nleft;
    SETIOV(ctp->iov, buf + ocb->offset, nbytes);
    _IO_SET_READ_NBYTES(ctp, nbytes);
    ocb->offset += nbytes;
    if (msg->i.nbytes > 0) ocb->attr->flags |= IOFUNC_ATTR_ATIME;
    return _RESMGR_NPARTS(1);
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb_)
{
    char text[2200], err[160];
    size_t n;
    iofunc_ocb_t *ocb = (iofunc_ocb_t *)ocb_;
    int st = iofunc_write_verify(ctp, msg, ocb_, NULL);
    ll_attr_t *a = (ll_attr_t *)ocb->attr;

    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    if (a->kind != RES_INGEST) return EBADF;
    n = msg->i.nbytes < sizeof text - 1 ? msg->i.nbytes : sizeof text - 1;
    if (resmgr_msgget(ctp, text, n, sizeof msg->i) != (int)n) return EIO;
    text[n] = 0;
    if (rm_ingest(text, n, g_host, g_port, g_session, err, sizeof err) != 0) {
        fprintf(stderr, "ll_rm: ingest failed: %s\n", err);
        return EIO;
    }
    _IO_SET_WRITE_NBYTES(ctp, msg->i.nbytes);
    return _RESMGR_NPARTS(0);
}

int main(int argc, char **argv)
{
    dispatch_t *dpp;
    resmgr_attr_t rattr;
    dispatch_context_t *ctp;
    static const char *const path[3] = { "/dev/lifeline/status", "/dev/lifeline/journal", "/dev/lifeline/ingest" };
    static const mode_t mode[3] = { S_IFNAM | 0444, S_IFNAM | 0444, S_IFNAM | 0222 };
    int i, opt;

    while ((opt = getopt(argc, argv, "H:p:s:P:")) != -1) {
        if (opt == 'H') snprintf(g_host, sizeof g_host, "%s", optarg);
        else if (opt == 'p') g_port = atoi(optarg);
        else if (opt == 's') snprintf(g_session, sizeof g_session, "%s", optarg);
        else if (opt == 'P') g_prio = atoi(optarg);
    }
    if (!rm_host_ok(g_host)) { fprintf(stderr, "rm: invalid -H host (IPv4 chars only)\n"); return 2; }
    if (!rm_session_ok(g_session)) { fprintf(stderr, "rm: invalid -s session id (1-64 of A-Z a-z 0-9 _ -)\n"); return 2; }
    if (g_port < 1 || g_port > 65535) { fprintf(stderr, "rm: invalid -p port\n"); return 2; }
    ll_rt_setup(g_prio, 0);
    dpp = dispatch_create();
    if (!dpp) { perror("rm: dispatch_create"); return 1; }
    memset(&rattr, 0, sizeof rattr);
    rattr.nparts_max = 1;
    rattr.msg_max_size = 4096;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &g_connect, _RESMGR_IO_NFUNCS, &g_io);
    g_io.read = io_read;
    g_io.write = io_write;
    for (i = 0; i < 3; i++) {
        iofunc_attr_init(&g_attr[i].attr, mode[i], NULL, NULL);
        g_attr[i].kind = i;
        if (resmgr_attach(dpp, &rattr, path[i], _FTYPE_ANY, 0, &g_connect, &g_io, &g_attr[i].attr) == -1) {
            perror("rm: resmgr_attach");
            return 1;
        }
    }
    ll_drop_abilities(0);
    fprintf(stderr, "rm: /dev/lifeline/{status,journal,ingest} attached (engine %s:%d session=%s)\n", g_host, g_port, g_session);
    ctp = dispatch_context_alloc(dpp);
    for (;;) {
        ctp = dispatch_block(ctp);
        if (!ctp) { perror("rm: dispatch_block"); return 1; }
        dispatch_handler(ctp);
    }
}
