/* A thread starts after the window's stop: its stack is never inspected. */
#include <pthread.h>
#include <stdlib.h>

static void *worker(void *arg) {
    int *slot = arg;
    *slot = 7;
    return NULL;
}

int main(void) {
    int ready = 1;
    int *slot = malloc(sizeof *slot);
    pthread_t thread;
    pthread_create(&thread, NULL, worker, slot);
    pthread_detach(thread);
    slot = NULL;
    return ready - 1;
}
