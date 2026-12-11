/* Step 1 - client. Build: qcc -Vgcc_ntox86_64 -o step1_client step1_client.c */
#include <stdio.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>

typedef struct { uint16_t type; char text[64]; } req_t;
typedef struct { int count; char text[64]; } rep_t;

int main(void)
{
    int coid = name_open("codelab_echo", 0);
    req_t rq = { 1, "hello QNX" };
    rep_t rp;
    if (coid == -1) { perror("name_open (is step1_server running?)"); return 1; }
    if (MsgSend(coid, &rq, sizeof rq, &rp, sizeof rp) == -1) { perror("MsgSend"); return 1; }
    printf("reply #%d: %s\n", rp.count, rp.text);
    name_close(coid);
    return 0;
}
