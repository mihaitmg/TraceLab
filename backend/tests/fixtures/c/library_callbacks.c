/* Callbacks a library calls unseen may hand it the only pointer to a block. */
#define _GNU_SOURCE
#include <search.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void (*Release)(void *);

static int kept = 0;

static void keep_once(void) {
    if (!kept) {
        kept = 1;
        putenv(strdup("TRACELAB_KEPT=1"));
    }
}

static int compare(const void *a, const void *b) {
    keep_once();
    return *(const int *)a - *(const int *)b;
}

static void release(void *key) {
    keep_once();
    free(key);
}

static int by_text(const void *a, const void *b) {
    return strcmp(a, b);
}

static void sort_values(void) {
    int values[] = {3, 1, 2};
    qsort(values, 3, sizeof values[0], compare);
    printf("%d %d\n", values[0], kept);
}

static void destroy_tree(void) {
    Release drop = release;
    void *root = NULL;
    char *key = strdup("key");
    tsearch(key, &root, by_text);
    tdestroy(root, drop);
    printf("%d\n", kept);
}

int main(void) {
    if (getchar() == 't') {
        destroy_tree();
    } else {
        sort_values();
    }
    return 0;
}
