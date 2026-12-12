/* A recording window stopping inside a callback the C library calls (qsort's
 * comparator): library frames sit between the stop and main. */
#include <stdio.h>
#include <stdlib.h>

static int compare(const void *a, const void *b) {
    int left = *(const int *)a;
    int right = *(const int *)b;
    return (left > right) - (left < right); /* compared */
}

int main(void) {
    int values[] = {5, 3, 9, 1, 7};
    qsort(values, 5, sizeof values[0], compare);
    int *kept = malloc(sizeof *kept);
    *kept = values[0];
    int *dropped = malloc(sizeof *dropped);
    free(dropped);
    printf("sorted %d\n", *kept);
    return 0;
}
