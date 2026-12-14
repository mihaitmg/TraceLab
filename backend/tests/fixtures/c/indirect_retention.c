/* A function reached through a pointer hands the only pointer to a block to a library
   function it calls through a pointer of its own. */
#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>

static char *text;

static int keep(int n) {
    int (*put)(char *) = putenv;
    (*put)(text);
    text = NULL;
    return n;
}

int main(void) {
    int (*hook)(int) = keep;
    int seen = 0;
    text = strdup("TRACELAB_FIRST=1");
    seen += (*hook)(1);
    text = strdup("TRACELAB_SECOND=1");
    seen += hook(1);
    seen += 1;
    seen += 1;
    return seen - 4;
}
