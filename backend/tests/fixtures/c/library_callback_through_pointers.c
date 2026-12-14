/* qsort runs a callback held in a variable, and the callback itself hands the only pointer
   to a block to a library function it calls through a pointer. No retaining library call is
   named anywhere, and libc keeps the pointer in memory of its own. */
#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>

typedef void (*AtExit)(int, void *);

static char *text = NULL;

static void release(int status, void *kept) {
    (void)status;
    free(kept);
}

static int compare(const void *a, const void *b) {
    if (text) {
        int (*later)(AtExit, void *) = on_exit;
        (*later)(release, text);
        text = NULL;
    }
    return *(const int *)a - *(const int *)b;
}

int main(void) {
    int (*order)(const void *, const void *) = compare;
    int values[] = {3, 1, 2};
    text = strdup("kept");
    qsort(values, 3, sizeof values[0], order);
    values[0] = 0;
    return values[0];
}
