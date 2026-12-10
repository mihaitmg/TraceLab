/* Allocated and handed to putenv on one line: the value only exists after the line runs. */
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

static void set_env(void) {
    char *s = NULL;
    s = strdup("K1=V1"); putenv(s);
    s = NULL;
    printf("%s\n", getenv("K1"));
}

int main(void) {
    set_env();
    return 0;
}
