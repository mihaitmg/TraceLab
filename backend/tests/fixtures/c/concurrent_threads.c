/* Reports how many of 20 threads, all alive at once, the process limit let it start.
   main waits first so that concurrent sessions all take their limits before any of
   their programs creates a thread. */
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>

#define WANTED 20

static void *wait_forever(void *arg) {
    pause();
    return arg;
}

static int start_threads(void) {
    pthread_t thread;
    pthread_attr_t attributes;
    int started = 0;
    pthread_attr_init(&attributes);
    pthread_attr_setstacksize(&attributes, 65536);
    usleep(1000000);
    while (started < WANTED && pthread_create(&thread, &attributes, wait_forever, NULL) == 0) {
        started++;
    }
    usleep(1000000);
    return started;
}

int main(void) {
    printf("started %d\n", start_threads());
    return 0;
}
