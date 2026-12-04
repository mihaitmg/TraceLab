/* Memory bugs on purpose: a use-after-free through a dangling pointer, then a leak. */
#include <stdio.h>
#include <stdlib.h>

struct Cell {
    int id;
    struct Cell *next;
};

int main(void) {
    struct Cell *kept = malloc(sizeof(struct Cell));
    kept->id = 1;
    kept->next = NULL;
    struct Cell *gone = malloc(sizeof(struct Cell));
    gone->id = 2;
    gone->next = kept;

    free(gone);             /* gone now dangles over a freed block */
    int stale = gone->id;   /* use-after-free read */
    printf("stale=%d\n", stale);
    gone = NULL;

    kept = NULL;            /* the last pointer to the block is gone: leaked */
    int pad = 0;
    for (int k = 1; k <= 4; k++)
        pad += k;
    printf("pad=%d\n", pad);
    return 0;
}
