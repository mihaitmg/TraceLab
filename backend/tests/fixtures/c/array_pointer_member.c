/* A struct member pointing at rows, next to a function pointer: neither is a struct. */
#include <stdlib.h>

struct Grid {
    int rows;
    int (*mat)[4];
    int (*sum)(struct Grid *);
};

static int total(struct Grid *grid) {
    int sum = 0;
    for (int i = 0; i < grid->rows; i++) {
        sum += grid->mat[i][3];
    }
    return sum;
}

int main(void) {
    struct Grid *grid = calloc(1, sizeof *grid);
    if (!grid) {
        return 1;
    }
    grid->rows = 3;
    grid->mat = calloc(3, sizeof *grid->mat);
    grid->sum = total;
    grid->mat[2][3] = 5;
    grid->mat[1][5] = 7;
    int sum = grid->sum(grid);
    free(grid->mat);
    free(grid);
    return sum == 5 ? 0 : 1;
}
