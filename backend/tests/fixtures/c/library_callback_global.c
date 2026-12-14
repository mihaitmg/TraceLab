/* Callbacks held in file-scope pointers, one through a typedef: each hands the only pointer
   to a block to a library function it calls through a pointer of its own. */
#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>

typedef int (*Order)(const void *, const void *);

static char *text;

static int compare(const void *a, const void *b) {
    int (*put)(char *) = putenv;
    if (text) {
        (*put)(text);
        text = NULL;
    }
    return *(const int *)a - *(const int *)b;
}

#ifdef NAMED
static Order order = compare;
#else
static int (*order)(const void *, const void *) = compare;
#endif

int main(void) {
    int values[] = {3, 1, 2};
    text = strdup("TRACELAB_KEPT=1");
    qsort(values, 3, sizeof values[0], order);
    values[0] = 0;
    values[0] = 0;
    return values[0];
}
