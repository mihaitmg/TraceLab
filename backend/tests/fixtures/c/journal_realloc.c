/* realloc in place, moving, failing and freeing. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

struct Rec {
    int v[5];
};

int main(void) {
    struct Rec *p = malloc(sizeof *p);
    p->v[0] = 1;
    p = realloc(p, 24);
    struct Rec *fence = malloc(sizeof *fence);
    struct Rec *old = p;
    p = realloc(p, 4096);
    old = NULL;
    size_t huge = SIZE_MAX / 2;
    struct Rec *q = realloc(p, huge);
    if (q == NULL)
        q = p;
    p = realloc(q, 0);
    printf("%d\n", fence != NULL && old == NULL && p == NULL);
    free(fence);
    return 0;
}
