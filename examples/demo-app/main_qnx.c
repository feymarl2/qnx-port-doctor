// The same daemon, ported the QNX way: native message passing + pulses,
// priority-inheriting mutex, periodic timer instead of a sleep loop.
// Build on QNX SDP 8.0:  qcc -Vgcc_ntox86_64 main_qnx.c -o sensor_daemon
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <time.h>

#define PULSE_SAMPLE 1

int main(void) {
    name_attach_t *attach = name_attach(NULL, "sensor_daemon", 0);
    if (!attach) { perror("name_attach"); return 1; }

    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, attach->chid, SIGEV_PULSE_PRIO_INHERIT,
                     PULSE_SAMPLE, 0);
    timer_t timer;
    timer_create(CLOCK_MONOTONIC, &ev, &timer);
    struct itimerspec its = { .it_interval = {0, 10000000},
                              .it_value    = {0, 10000000} };
    timer_settime(timer, 0, &its, NULL);

    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT);

    for (;;) {
        struct _pulse pulse;
        int rcvid = MsgReceive(attach->chid, &pulse, sizeof(pulse), NULL);
        if (rcvid == 0 && pulse.code == PULSE_SAMPLE) {
            printf("sample (drift-free, pulse-driven)\n");
        } else if (rcvid > 0) {
            MsgReply(rcvid, EOK, NULL, 0);
        }
    }
}
