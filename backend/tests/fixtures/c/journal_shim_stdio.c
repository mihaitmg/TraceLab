#include <stdio.h>
#include <stdlib.h>

static int cmp(const void *a, const void *b) {
    return *(const int *)a - *(const int *)b;
}

int main(int argc, char **argv) {
    int values[64];
    for (int i = 0; i < 64; i++) {
        values[i] = (i * 37) % 64;
    }
    qsort(values, 64, sizeof values[0], cmp);
    printf("first=%d last=%d argc=%d\n", values[0], values[63], argc);
    puts("stdio only");
    FILE *self = fopen(argv[0], "rb");
    if (self != NULL) {
        char head[16];
        size_t got = fread(head, 1, sizeof head, self);
        printf("read=%zu\n", got);
        fclose(self);
    }
    return 0;
}
