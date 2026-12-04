/* A heap-allocated int ** matrix: one row block per pointer slot. */
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    int rows = 3;
    int cols = 4;
    int **grid = malloc(rows * sizeof(int *));
    for (int r = 0; r < rows; r++)
        grid[r] = malloc(cols * sizeof(int));
    for (int r = 0; r < rows; r++)
        for (int c = 0; c < cols; c++)
            grid[r][c] = r * 10 + c;
    printf("corner=%d\n", grid[rows - 1][cols - 1]);
    for (int r = 0; r < rows; r++)
        free(grid[r]);
    free(grid);
    return 0;
}
