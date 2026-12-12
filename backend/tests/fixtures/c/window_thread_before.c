/* A thread runs before the window: its stack is never inspected. */
#include <pthread.h>
#include <stdlib.h>

static void *worker(void *arg) {
    int *slot = arg;
    *slot = 7;
    return NULL;
}

int main(void) {
    int value = 0;
    pthread_t thread;
    pthread_create(&thread, NULL, worker, &value);
    pthread_join(thread, NULL);
    int *copy = malloc(sizeof *copy);
    *copy = value;
    free(copy);
    return 0;
}
