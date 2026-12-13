// Demo sensor daemon (Linux original) — intentionally full of porting traps.
#include <sys/epoll.h>
#include <sys/timerfd.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static void *sampler(void *arg) {
    (void)arg;
    while (1) {
        pthread_mutex_lock(&lock);
        printf("sample\n");
        pthread_mutex_unlock(&lock);
        usleep(10000); /* drift-prone 10 ms loop */
    }
    return NULL;
}

int main(void) {
    int ep = epoll_create1(0);
    int tfd = timerfd_create(CLOCK_MONOTONIC, 0);
    pthread_t th;
    pthread_create(&th, NULL, sampler, NULL);
    char *buf = malloc(4096);
    FILE *f = fopen("/proc/uptime", "r");
    (void)ep; (void)tfd; (void)buf; (void)f;
    return 0;
}
