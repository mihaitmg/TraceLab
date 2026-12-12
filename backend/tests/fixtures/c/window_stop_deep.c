/* A recording window stopping deep in a recursion, then exiting with a status. */
#include <stdio.h>
#include <stdlib.h>

struct Cell {
    int depth;
    struct Cell *up;
};

static struct Cell *dive(struct Cell *up, int depth) {
    struct Cell *cell = malloc(sizeof *cell);
    cell->depth = depth;
    cell->up = up;
    if (depth == 6) {
        return cell; /* deepest */
    }
    return dive(cell, depth + 1);
}

int main(int argc, char **argv) {
    (void)argv;
    struct Cell *top = dive(NULL, 0);
    while (top != NULL) {
        struct Cell *up = top->up;
        free(top);
        top = up;
    }
    int *kept = malloc(sizeof *kept);
    *kept = 1;
    printf("tail done\n");
    if (argc > 5) {
        free(kept);
    }
    if (getchar() == 'x') {
        exit(3);
    }
    return 0;
}
