/* The window stops inside a helper whose caller hands its result to libc mid-line. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *entry_for(const char *text) {
    char *copy = strdup(text);
    return copy; /* inside the helper */
}

int main(void) {
    putenv(entry_for("TRACELAB_CALLER=1"));
    printf("%s\n", getenv("TRACELAB_CALLER"));
    return 0;
}
