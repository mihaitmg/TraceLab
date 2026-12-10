/* A helper starts the worker, so in "over" mode no stepped line of main shows the spawn.
   The worker keeps the only pointer to the block until main lets it free it. */
#include <pthread.h>
#include <semaphore.h>
#include <stdlib.h>

static sem_t go;

static void *worker(void *arg) {
    int *value = arg;
    sem_wait(&go);
    free(value);
    return NULL;
}

static pthread_t start(int *value) {
    pthread_t thread;
    pthread_create(&thread, NULL, worker, value);
    return thread;
}

int main(void) {
    sem_init(&go, 0, 0);
    int *value = malloc(sizeof *value);
    *value = 42;
    pthread_t thread = start(value);
    value = NULL;
    sem_post(&go);
    pthread_join(thread, NULL);
    return 0;
}
