/* Accesses whose pointer an earlier statement of the same line rebinds, assignments in
   the middle of a ternary whose condition is false, and a chained store: only the store
   through a freed pointer really touches released memory. */
#include <stdio.h>
#include <stdlib.h>

struct Cell {
    int id;
    int *buf;
};

int main(void) {
    struct Cell *p = malloc(sizeof *p);
    p->id = 0;
    free(p);
    p = malloc(sizeof *p); p->id = 1;

    int *small = malloc(2 * sizeof(int));
    int *big = malloc(8 * sizeof(int));
    int *q = small;
    q = big; q[5] = 1;

    p->buf = malloc(2 * sizeof(int));
    free(p->buf);
    p->buf = malloc(8 * sizeof(int)); p->buf[5] = 2;

    int ok = 0, x = 0;
    ok ? x = small[9] : 0;
    struct Cell *gone = malloc(sizeof *gone);
    gone->id = 3;
    free(gone);
    ok ? x = gone->id : 0;

    printf("%d %d %d\n", p->id, q[5] + p->buf[5], x);
    free(p->buf);
    free(p);
    free(small);
    free(big);

    long *slot = malloc(4 * sizeof *slot);
    free(slot);
    long a = 0;
    a = slot[3] = 5;
    return (int)a - 5;
}
