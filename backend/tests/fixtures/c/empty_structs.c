/* GNU C empty structs: sizeof is 0, so the crawl has no bytes to read in either. */
#include <stdio.h>
#include <stdlib.h>

struct Empty {};
struct Tail {
    int items[0];
};
struct Holder {
    struct Empty *e;
    struct Tail *t;
    int x;
};

int main(void) {
    struct Holder *h = malloc(sizeof *h);
    h->e = malloc(1);
    h->t = malloc(1);
    h->x = 7;
    printf("x=%d\n", h->x);
    free(h->t);
    free(h->e);
    free(h);
    return 0;
}
