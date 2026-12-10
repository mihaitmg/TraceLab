/* Blocks returned by user calls sit in the caller's temporaries while the line goes on. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *make(const char *s) {
    char *p = strdup(s);
    return p;
}

static void both(char *a, char *b) {
    printf("%s %s\n", a, b);
    free(a);
    free(b);
}

int main(void) {
    both(make("first"), make("second"));
    both(strdup("x"), make("third"));
    return 0;
}
