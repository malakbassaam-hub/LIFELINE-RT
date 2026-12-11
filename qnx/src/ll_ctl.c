/* ll_ctl.c - command-line control for a running LIFELINE-QNX stack. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "llclient.h"
#include "ll_rm_core.h"

static int usage(void)
{
    fprintf(stderr,
        "usage: ll_ctl status            combined JSON telemetry (supervisor, governor, bus)\n"
        "       ll_ctl ping              round-trip time to each service\n"
        "       ll_ctl journal [N]       tail of the action journal\n"
        "       ll_ctl kill <bus|governor|rm|engine>   fault injection via the supervisor\n"
        "       ll_ctl ingest \"[class:] text\" [port] [session]   inject a report into the engine\n");
    return 2;
}

int main(int argc, char **argv)
{
    static char buf[16384];
    llc_set_fault_token(getenv("LIFELINE_FAULT_TOKEN"));
    if (argc < 2) return usage();
    if (!strcmp(argv[1], "status")) {
        rm_render_status(buf, sizeof buf);
        fputs(buf, stdout);
        return 0;
    }
    if (!strcmp(argv[1], "ping")) {
        static const char *const n[3] = { "governor", "bus", "supervisor" };
        int i, rc = 0;
        for (i = 0; i < 3; i++) {
            uint64_t rtt = 0;
            int r = llc_ping(i, &rtt);
            printf("%-10s %s  rtt=%.1f us\n", n[i], r == 0 ? "up  " : "DOWN", rtt / 1e3);
            if (r) rc = 1;
        }
        return rc;
    }
    if (!strcmp(argv[1], "journal")) {
        rm_render_journal(buf, sizeof buf, argc > 2 ? atoi(argv[2]) : 20);
        fputs(buf, stdout);
        return 0;
    }
    if (!strcmp(argv[1], "events")) {
        int rc = llc_sup_events(buf, sizeof buf);
        if (rc < 0) { fprintf(stderr, "events: %s\n", strerror(-rc)); return 1; }
        fputs(buf, stdout);
        return 0;
    }
    if (!strcmp(argv[1], "kill") && argc > 2) {
        int rc = llc_sup_kill(argv[2]);
        printf("kill %s: %s\n", argv[2], rc == 0 ? "sent SIGKILL" : "failed");
        return rc ? 1 : 0;
    }
    if (!strcmp(argv[1], "ingest") && argc > 2) {
        char err[160];
        int rc = rm_ingest(argv[2], strlen(argv[2]), "127.0.0.1", argc > 3 ? atoi(argv[3]) : 8000,
                           argc > 4 ? argv[4] : "default", err, sizeof err);
        printf("ingest: %s\n", rc == 0 ? "accepted" : err);
        return rc ? 1 : 0;
    }
    return usage();
}
