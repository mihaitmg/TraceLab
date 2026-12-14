#include <stdlib.h>
#include <string.h>

typedef int Row[4];
typedef int (*Rows)[4];

int corner(int m[][4], int row) {
    int seen = m[row][0];
    seen += m[0][5];
    return seen;
}

int main(void) {
    int (*mat)[4] = malloc(8 * sizeof *mat);
    memset(mat, 0, 8 * sizeof *mat);
    mat[5][0] = 1;
    mat[0][6] = 2;
    mat[8][0] = 3;
    int grid[6][4] = {{0}};
    int total = corner(grid, 5);
    Row *by_row = mat;
    Rows by_name = mat;
    void *raw = mat;
    free(mat);
    total += mat[1][1];
    return total * 0 + (raw != by_row) + (raw != by_name);
}
