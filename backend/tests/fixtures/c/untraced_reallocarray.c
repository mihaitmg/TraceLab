/* reallocarray moves its block like realloc. */
#define _GNU_SOURCE
#include <stdlib.h>

int main(void) {
    int *p = malloc(16);
    int *q = malloc(16);
    p = reallocarray(p, 100, sizeof *p);
    free(q);
    free(p);
    return 0;
}
