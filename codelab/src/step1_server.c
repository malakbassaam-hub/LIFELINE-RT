/* Step 1 - a named message-passing server. Build: qcc -Vgcc_ntox86_64 -o step1_server step1_server.c */
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>

typedef struct { uint16_t type; char text[64]; } req_t;
typedef struct { int count; char text[64]; } rep_t;

int main(void)
{
    name_attach_t *att = name_attach(NULL, "codelab_echo", 0);   /* appears as /dev/name/local/codelab_echo */
    union { uint16_t type; struct _pulse pulse; req_t req; } r;
    rep_t rep;
    int rcvid, n = 0;

    if (!att) { perror("name_attach"); return 1; }
    puts("codelab_echo: waiting for messages");
    for (;;) {
        rcvid = MsgReceive(att->chid, &r, sizeof r, NULL);
        if (rcvid == -1) { perror("MsgReceive"); break; }
        if (rcvid == 0) {                                   /* pulses arrive with rcvid 0 */
            if (r.pulse.code == _PULSE_CODE_DISCONNECT) ConnectDetach(r.pulse.scoid);
            continue;
        }
        rep.count = ++n;
        snprintf(rep.text, sizeof rep.text, "echo: %.57s", r.req.text);
        MsgReply(rcvid, EOK, &rep, sizeof rep);             /* the client is blocked until this call */
    }
    name_detach(att, 0);
    return 0;
}
