#include <stdio.h>
#include <stdlib.h>

int main(void) {
    size_t huge = (size_t)1 << 40;
    char *a = malloc(24);
    char *b = realloc(a, 40);
    char *blocker = malloc(16);
    char *c = realloc(b, 4096);
    char *d = realloc(NULL, 16);
    char *e = realloc(d, 0);
    char *f = realloc(c, huge);
    printf("%lx %lx %lx %lx %lx %lx %d %d\n", (unsigned long)a, (unsigned long)b,
           (unsigned long)blocker, (unsigned long)c, (unsigned long)d, (unsigned long)e,
           e == NULL, f == NULL);
    free(c);
    free(blocker);
    return 0;
}
