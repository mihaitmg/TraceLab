#include <stdio.h>
#include <stdlib.h>

struct Grid {
    int rows;
    int cells[2][3];
};

int main(void) {
    int scores[4] = {7, 3, 9, 4};
    int total = 0;
    for (int k = 0; k <= 4; k++) {
        total += scores[k];
    }
    int *slots = malloc(3 * sizeof(int));
    for (int k = 0; k < 3; k++)
        slots[k] = k * k;
    slots[3] = 42;
    int peek = scores[1];
    struct Grid grid = {2, {{1, 2, 3}, {4, 5, 6}}};
    struct Grid *g = &grid;
    int corner = g->cells[1][2];
    int beyond = g->cells[1][3];
    printf("%d %d %d %d %d\n", total, slots[2], peek, corner, beyond);
    free(slots);
    return 0;
}
