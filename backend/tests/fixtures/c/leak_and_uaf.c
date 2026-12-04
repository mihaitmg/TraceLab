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
    free(gone);
    int stale = gone->id;
    printf("stale=%d\n", stale);
    gone = NULL;
    kept = NULL;
    int pad = 0;
    pad += 1;
    pad += 2;
    pad += 3;
    pad += 4;
    printf("pad=%d\n", pad);
    return 0;
}
