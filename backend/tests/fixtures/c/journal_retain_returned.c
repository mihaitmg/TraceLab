/* putenv keeps a block a user function returns: no allocation happens on the line. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *pick(char **values, int i) {
    return values[i];
}

int main(void) {
    char *values[2];
    values[0] = strdup("TRACELAB_P=1");
    values[1] = NULL;
    putenv(pick(values, 0));
    values[0] = NULL;
    printf("%s\n", getenv("TRACELAB_P"));
    return 0;
}
