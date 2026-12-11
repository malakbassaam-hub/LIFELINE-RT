/*
 * HOST TEST DOUBLE - NOT QNX.
 * A small subset of <sys/neutrino.h> re-implemented over POSIX threads and
 * unix-domain sockets so the LIFELINE-QNX service logic can be exercised on a
 * Linux/macOS host. It models native message passing (name_attach, MsgSend,
 * MsgReceive, MsgReply, pulses, SIGEV_PULSE timers, TimerTimeout). It does NOT
 * model the microkernel scheduler, priority inheritance or real-time behaviour.
 * Nothing produced with it is QNX evidence. Built only with -DLL_HOST_MOCK.
 */
#ifndef HOST_MOCK_NEUTRINO_H
#define HOST_MOCK_NEUTRINO_H
#include <errno.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
#include <time.h>

#ifndef EOK
#define EOK 0
#endif
#define ND_LOCAL_NODE 0
#define _NTO_SIDE_CHANNEL 0x40000000
#define _NTO_CHF_FIXED_PRIORITY 0x0001
#define _NTO_CHF_UNBLOCK 0x0002
#define _NTO_CHF_DISCONNECT 0x0004
#ifndef TIMER_ABSTIME
#define TIMER_ABSTIME 0x1
#endif
#define _NTO_TIMEOUT_SEND 0x1
#define _NTO_TIMEOUT_REPLY 0x2
#define _PULSE_CODE_DISCONNECT (-33)
#define _PULSE_CODE_UNBLOCK (-32)
#define SIGEV_PULSE_PRIO_INHERIT (-1)

struct _pulse {
    uint16_t type;
    uint16_t subtype;
    int8_t code;
    uint8_t zero[3];
    union sigval value;
    int32_t scoid;
};

struct _msg_info {
    int32_t pid, tid, chid, scoid, coid, msglen, srcmsglen, dstmsglen;
};

int ChannelCreate(unsigned flags);
int ChannelDestroy(int chid);
int ConnectAttach(uint32_t nd, pid_t pid, int chid, unsigned index, int flags);
int ConnectDetach(int coid);
int MsgSend(int coid, const void *smsg, int sbytes, void *rmsg, int rbytes);
int MsgReceive(int chid, void *msg, int bytes, struct _msg_info *info);
int MsgReply(int rcvid, int status, const void *msg, int bytes);
int MsgError(int rcvid, int err);
int MsgSendPulse(int coid, int priority, int code, int value);
int TimerTimeout(clockid_t id, int flags, const struct sigevent *notify, const uint64_t *ntime, uint64_t *otime);
void mock_sigev_pulse_init(struct sigevent *ev, int coid, int prio, int code, int value);
#define SIGEV_PULSE_INIT(ev, coid, prio, code, value) mock_sigev_pulse_init((ev), (coid), (prio), (code), (value))
#endif
