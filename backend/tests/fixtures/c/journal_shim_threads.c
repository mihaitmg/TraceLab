#include <pthread.h>
#include <stdlib.h>

#define THREADS 4
#define ROUNDS 200

static void *worker(void *arg) {
    size_t base = (size_t)arg;
    for (int i = 0; i < ROUNDS; i++) {
        char *p = malloc(base + (size_t)i % 7 + 1);
        p[0] = 1;
        free(p);
    }
    return NULL;
}

int main(void) {
    pthread_t threads[THREADS];
    for (size_t t = 0; t < THREADS; t++) {
        if (pthread_create(&threads[t], NULL, worker, (void *)(t * 16)) != 0)
            return 2; /* no thread to join: report it instead of crashing */
    }
    for (int t = 0; t < THREADS; t++) {
        pthread_join(threads[t], NULL);
    }
    return 0;
}
