/* Blocks handed to libc after the window's stop: the exit report may not call them lost. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    int ready = 1;
    char *entry = strdup("TRACELAB_TAIL=1");
    putenv(entry);
    entry = NULL;
    printf("%d %s\n", ready, getenv("TRACELAB_TAIL"));
    return 0;
}
