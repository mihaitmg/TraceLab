/* Cache-friendly vs cache-unfriendly traversal of a 16 MiB matrix (larger than LL). */
#include <stdio.h>

#define N 2048

static int m[N][N];

static long by_rows(void) {
    long sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            sum += m[i][j];
    return sum;
}

static long by_cols(void) {
    long sum = 0;
    for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++)
            sum += m[i][j];
    return sum;
}

int main(void) {
    long rows = by_rows();
    long cols = by_cols();
    printf("%ld %ld\n", rows, cols);
    return 0;
}
