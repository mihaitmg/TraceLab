/* Heavy stdio and qsort with no user heap: libc's own allocations are never the user's. */
#include <stdio.h>
#include <stdlib.h>

static int compare(const void *a, const void *b) {
    return *(const int *)a - *(const int *)b;
}

int main(void) {
    int values[64];
    for (int i = 0; i < 64; i++)
        values[i] = (i * 37) % 64;
    qsort(values, 64, sizeof values[0], compare);
    FILE *sink = fopen("/dev/null", "w");
    for (int i = 0; i < 64; i++)
        fprintf(sink, "%d ", values[i]);
    fclose(sink);
    char text[32];
    snprintf(text, sizeof text, "%d..%d", values[0], values[63]);
    printf("%s\n", text);
    puts("done");
    return 0;
}
