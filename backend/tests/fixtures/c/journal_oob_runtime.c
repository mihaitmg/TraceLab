/* Bounds of runtime-sized blocks: a strdup copy and a block sized from input. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    char *d = strdup("abc");
    char last = d[3];
    d[4] = 'x';
    int n = 0;
    if (scanf("%d", &n) != 1)
        return 1;
    int *b = malloc(n * sizeof(int));
    b[0] = last;
    b[n] = 1;
    printf("%d\n", b[0]);
    free(b);
    free(d);
    return 0;
}
