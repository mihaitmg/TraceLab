/* A library call allocates an argument, then the same line steps into a user call: the
   block sits in main's temporaries only. Both argument orders, so either evaluation order
   (right to left on amd64, left to right on arm64) runs the library call first once. */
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
    both(strdup("x"), make("left"));
    both(make("right"), strdup("y"));
    strdup("dropped");
    return 0;
}
