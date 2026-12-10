#include <stdlib.h>
#include <string.h>

static void *make(void) {
    return malloc(12);
}

static void consume(void *p) {
    free(p);
}

int main(void) {
    const char *s = "hello";
    char *c = malloc(strlen(s) + 1);
    void *z = calloc(3, 8);
    void *m = make();
    consume(malloc(8));
    void *e = malloc(0);
    if (c == NULL || z == NULL || m == NULL || e == NULL) {
        return 1;
    }
    strcpy(c, s);
    free(c);
    free(z);
    free(m);
    free(e);
    return 0;
}
