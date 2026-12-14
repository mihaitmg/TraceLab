#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct Cell {
    int v;
};

static int calls;

static char *make(void) {
    calls++;
    return strdup("TRACELAB_MADE=1");
}

static int next(void) {
    return calls++ & 1;
}

/* Judging a line must never run the calls or the assignments written on it. */
int main(void) {
    char *(*maker)(void) = make;
    int (*fn)(void) = next;
    int (*fns[1])(void) = {next};
    int data[4] = {1, 2, 3, 4};
    struct Cell one = {1}, two = {2};
    struct Cell *cells[4] = {&one, &two, &one, &two};
    int i = 1, sum = 0;
    putenv((*maker)());
    printf("made %d\n", calls);
    sum += data[(*fn)()];
    sum += data[fns[0]()];
    sum += cells[next()]->v;
    printf("calls %d\n", calls);
    sum += cells[i++]->v;
    sum += data[i >>= 1];
    sum += data[i <<= 1];
    printf("i %d sum %d\n", i, sum);
    return 0;
}
