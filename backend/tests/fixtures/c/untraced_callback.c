/* tdestroy runs a user callback that frees every key, out of the trace's sight. */
#define _GNU_SOURCE
#include <search.h>
#include <stdlib.h>

static int compare(const void *a, const void *b) { return *(const int *)a - *(const int *)b; }
static void release(void *key) { free(key); }

int main(void) {
    void *root = NULL;
    for (int i = 0; i < 3; i++) {
        int *key = malloc(sizeof *key);
        *key = i;
        tsearch(key, &root, compare);
    }
    tdestroy(root, release);
    root = NULL;
    return 0;
}
