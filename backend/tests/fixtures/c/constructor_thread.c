/* A constructor starts a detached thread before main and hands it the only pointer to a
   block: no stack the stepper reads holds it, yet nothing has leaked. */
#include <pthread.h>
#include <stdlib.h>
#include <unistd.h>

static void *hold(void *block) {
    volatile void *mine = block;
    for (;;) {
        sleep(1);
    }
    return (void *)mine;
}

__attribute__((constructor)) static void start(void) {
    pthread_t worker;
    pthread_create(&worker, NULL, hold, malloc(32));
    pthread_detach(worker);
}

int main(void) {
    int steps = 0;
    steps++;
    return steps - 1;
}
