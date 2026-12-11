/*
 * HOST TEST DOUBLE - NOT QNX. Declarations only, used with -fsyntax-only to
 * catch typos in ll_rm.c. The resource-manager glue cannot execute on a host;
 * it is only ever run on QNX. These declarations are written from the QNX 8.0
 * documentation and are NOT authoritative: the real compiler is.
 */
#ifndef HOST_MOCK_IOFUNC_H
#define HOST_MOCK_IOFUNC_H
#include <sys/dispatch.h>
#include <sys/stat.h>
#define S_IFNAM 0x5000
#define _FTYPE_ANY 0
#define _RESMGR_CONNECT_NFUNCS 12
#define _RESMGR_IO_NFUNCS 30
#define _IO_XTYPE_MASK 0xff
#define _IO_XTYPE_NONE 0
#define IOFUNC_ATTR_ATIME 1
typedef struct { int dummy[8]; } resmgr_connect_funcs_t;
typedef struct { unsigned flags; int pad[16]; } iofunc_attr_t;
typedef struct { iofunc_attr_t *attr; long offset; } iofunc_ocb_t;
#define RESMGR_OCB_T iofunc_ocb_t
typedef struct { int nparts_max; int msg_max_size; int pad[8]; } resmgr_attr_t;
typedef struct { struct { int xtype; unsigned nbytes; } i; } io_read_t;
typedef struct { struct { int xtype; unsigned nbytes; } i; } io_write_t;
typedef struct { void *iov; } resmgr_context_t;
typedef struct _io_funcs {
    int (*read)(resmgr_context_t *, io_read_t *, iofunc_ocb_t *);
    int (*write)(resmgr_context_t *, io_write_t *, iofunc_ocb_t *);
    int pad[40];
} resmgr_io_funcs_t;
typedef struct { int dummy; } dispatch_context_t;
int iofunc_read_verify(resmgr_context_t *, io_read_t *, iofunc_ocb_t *, int *);
int iofunc_write_verify(resmgr_context_t *, io_write_t *, iofunc_ocb_t *, int *);
void iofunc_func_init(unsigned, resmgr_connect_funcs_t *, unsigned, resmgr_io_funcs_t *);
void iofunc_attr_init(iofunc_attr_t *, mode_t, iofunc_attr_t *, void *);
dispatch_t *dispatch_create(void);
dispatch_context_t *dispatch_context_alloc(dispatch_t *);
dispatch_context_t *dispatch_block(dispatch_context_t *);
int dispatch_handler(dispatch_context_t *);
int resmgr_attach(dispatch_t *, resmgr_attr_t *, const char *, int, unsigned, const resmgr_connect_funcs_t *, const resmgr_io_funcs_t *, void *);
int resmgr_msgget(resmgr_context_t *, void *, int, int);
#define SETIOV(iov_, p_, n_) ((void)(iov_), (void)(p_), (void)(n_))
#define _IO_SET_READ_NBYTES(ctp, n) ((void)(ctp), (void)(n))
#define _IO_SET_WRITE_NBYTES(ctp, n) ((void)(ctp), (void)(n))
#define _RESMGR_NPARTS(n) (n)
#endif
