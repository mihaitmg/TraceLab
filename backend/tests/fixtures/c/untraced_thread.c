/* A thread frees the block it is handed; the traced main thread never sees the free. */
#include <pthread.h>
#include <stdlib.h>

static void *worker(void *arg) {
    int *value = arg;
    int copy = *value;
    free(value);
    return (void *)(long)copy;
}

int main(void) {
    pthread_t thread;
    for (int i = 0; i < 2; i++) {
        int *arg = malloc(sizeof *arg);
        *arg = i;
        pthread_create(&thread, NULL, worker, arg);
        pthread_join(thread, NULL);
    }
    return 0;
}
