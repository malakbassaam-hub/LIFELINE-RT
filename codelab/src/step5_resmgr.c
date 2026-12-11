/* Step 5 - a resource manager: /dev/hello/counter. `cat` it and the counter increments; `echo 100 >` resets it.
 * Build: qcc -Vgcc_ntox86_64 -o step5 step5_resmgr.c */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/neutrino.h>

static resmgr_connect_funcs_t cf;
static resmgr_io_funcs_t iof;
static iofunc_attr_t attr;
static int counter;

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb_)
{
    iofunc_ocb_t *ocb = (iofunc_ocb_t *)ocb_;
    static char buf[32];
    size_t total, n;
    int st = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    if (ocb->offset == 0) snprintf(buf, sizeof buf, "%d\n", ++counter);   /* new value per open+read */
    total = strlen(buf);
    if ((size_t)ocb->offset >= total) { _IO_SET_READ_NBYTES(ctp, 0); return _RESMGR_NPARTS(0); }
    n = total - (size_t)ocb->offset < msg->i.nbytes ? total - (size_t)ocb->offset : msg->i.nbytes;
    SETIOV(ctp->iov, buf + ocb->offset, n);
    _IO_SET_READ_NBYTES(ctp, n);
    ocb->offset += n;
    return _RESMGR_NPARTS(1);
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb_)
{
    iofunc_ocb_t *ocb = (iofunc_ocb_t *)ocb_;
    char tmp[16] = { 0 };
    size_t n = msg->i.nbytes < sizeof tmp - 1 ? msg->i.nbytes : sizeof tmp - 1;
    int st = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    if (resmgr_msgget(ctp, tmp, n, sizeof msg->i) != (int)n) return EIO;
    counter = atoi(tmp);
    _IO_SET_WRITE_NBYTES(ctp, msg->i.nbytes);
    return _RESMGR_NPARTS(0);
}

int main(void)
{
    dispatch_t *dpp = dispatch_create();
    resmgr_attr_t ra;
    dispatch_context_t *ctp;
    memset(&ra, 0, sizeof ra);
    ra.nparts_max = 1; ra.msg_max_size = 2048;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &cf, _RESMGR_IO_NFUNCS, &iof);
    iof.read = io_read; iof.write = io_write;
    iofunc_attr_init(&attr, S_IFNAM | 0666, NULL, NULL);
    if (!dpp || resmgr_attach(dpp, &ra, "/dev/hello/counter", _FTYPE_ANY, 0, &cf, &iof, &attr) == -1) { perror("attach"); return 1; }
    ctp = dispatch_context_alloc(dpp);
    for (;;) { ctp = dispatch_block(ctp); dispatch_handler(ctp); }
}
