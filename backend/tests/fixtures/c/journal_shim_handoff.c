#include <pthread.h>
#include <stdlib.h>

#define ROUNDS 300

/* main allocates, the consumer thread frees, in lockstep: each block main gets next
   can be the one the other thread just released. */
static void *slot;
static int produced;
static int consumed;
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;

static void *consumer(void *arg) {
    (void)arg;
    for (int i = 0; i < ROUNDS; i++) {
        pthread_mutex_lock(&mutex);
        while (produced <= i) {
            pthread_cond_wait(&changed, &mutex);
        }
        free(slot);
        consumed++;
        pthread_cond_broadcast(&changed);
        pthread_mutex_unlock(&mutex);
    }
    return NULL;
}

int main(void) {
    pthread_t t;
    if (pthread_create(&t, NULL, consumer, NULL) != 0)
        return 2;
    for (int i = 0; i < ROUNDS; i++) {
        char *p = malloc(24);
        p[0] = 1;
        pthread_mutex_lock(&mutex);
        slot = p;
        produced++;
        pthread_cond_broadcast(&changed);
        while (consumed <= i) {
            pthread_cond_wait(&changed, &mutex);
        }
        pthread_mutex_unlock(&mutex);
    }
    pthread_join(t, NULL);
    return 0;
}
