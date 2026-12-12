/* Blocks handed to libc before the window opens: no leak may be judged after it. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    putenv(strdup("TRACELAB_WINDOW=1"));
    char *buf = malloc(BUFSIZ);
    setvbuf(stdout, buf, _IOFBF, BUFSIZ);
    buf = NULL;
    int *values = malloc(4 * sizeof *values);
    for (int i = 0; i < 4; i++) {
        values[i] = i;
    }
    values = NULL;
    printf("%s\n", getenv("TRACELAB_WINDOW"));
    return 0;
}
