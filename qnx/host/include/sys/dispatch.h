/* HOST TEST DOUBLE - NOT QNX. Subset of <sys/dispatch.h>: name_attach family only. */
#ifndef HOST_MOCK_DISPATCH_H
#define HOST_MOCK_DISPATCH_H
#include <sys/neutrino.h>
typedef struct _dispatch dispatch_t;
typedef struct _name_attach {
    dispatch_t *dpp;
    int chid;
    int mntid;
    int zero[2];
} name_attach_t;
name_attach_t *name_attach(dispatch_t *dpp, const char *path, unsigned flags);
int name_detach(name_attach_t *attach, unsigned flags);
int name_open(const char *name, int flags);
int name_close(int coid);
#endif
