/* 200,000 malloc/free pairs before the window: far more than one journal lap. */
#include <stdlib.h>

struct Pair {
    int key;
    struct Pair *next;
};

static void churn(int rounds) {
    for (int i = 0; i < rounds; i++) {
        free(malloc(16));
    }
}

int main(void) {
    churn(200000);
    struct Pair *first = malloc(sizeof *first);
    first->key = 1;
    first->next = malloc(sizeof *first->next);
    first->next->key = 2;
    first->next->next = NULL;
    free(first->next);
    free(first);
    return 0;
}
