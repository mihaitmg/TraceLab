#define _GNU_SOURCE
#include <search.h>
#include <stdlib.h>
#include <string.h>

static int cmp(const void *a, const void *b) {
    return strcmp(a, b);
}

static void release(void *node) {
    free(node);
}

int main(void) {
    const char *keys[] = {"delta", "alpha", "charlie", "bravo"};
    void *first = NULL;
    void *second = NULL;
    for (int i = 0; i < 4; i++) {
        tsearch(strdup(keys[i]), &first, cmp);
        tsearch(strdup(keys[i]), &second, cmp);
    }
    tdestroy(first, free);
    tdestroy(second, release);
    return 0;
}
